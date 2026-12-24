"""System Monitoring Agent — Working MVP.

Usage:
    python main.py chat                  Interactive chat (needs LLM credentials)
    python main.py health                Quick health summary (works without LLM)
    python main.py incidents             Show recent anomaly events (works without LLM)
    python main.py monitor               Continuous monitoring (works without LLM)
    python main.py monitor --slack       Continuous monitoring + Slack

  Multi-cluster (Phase 3):
    python main.py cluster --id NAME --region URL    Run as cluster edge agent
    python main.py region --id NAME --port 8080      Run region plane with chat
    python main.py region --headless                 Run region plane API only

  Multi-region (Phase 4):
    python main.py global --regions '{"us-east-1":"http://h1:8080"}'
    python main.py global --headless --regions '...'
"""

import sys
import os
import logging
import threading
import time
import json
import signal

from config_loader import load_thresholds, load_yaml
from detector import AnomalyDetector
from plugins.secrets_scanner import redact
from plugins.approvals import handle_cli_command
from plugins.logging_setup import setup_logging

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

setup_logging(os.environ.get("LOG_LEVEL", "WARNING"))


def _handle_signal(signum, frame):
    # Every run loop already stops cleanly on KeyboardInterrupt.
    raise KeyboardInterrupt


signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)


class BackgroundMonitor:
    """Collects system metrics, runs anomaly detection, optionally notifies Slack."""

    def __init__(self, notify_slack: bool = False):
        self.detector = AnomalyDetector(load_thresholds())
        self.events: list = []
        self._running = False
        self._notify_slack = notify_slack
        self._slack_channels = {}
        if notify_slack:
            nc = load_yaml("notifications.yaml").get("notifications", {}).get("slack", {})
            self._slack_channels = nc.get("channels", {})

    def collect_once(self) -> dict:
        import psutil
        mem = psutil.virtual_memory()
        disk = psutil.disk_usage("/")
        load = os.getloadavg()
        return {
            "cpu_percent": psutil.cpu_percent(interval=1),
            "memory_percent": mem.percent,
            "disk_percent": disk.percent,
            "load_per_core": load[0] / (os.cpu_count() or 1),
        }

    def check(self) -> list:
        metrics = self.collect_once()
        return self.detector.check(metrics)

    def _notify(self, event):
        if not self._notify_slack:
            return
        try:
            from tools.notifications import notify_slack as _slack
            channel = self._slack_channels.get(event.severity, "")
            _slack(f"[{event.severity.upper()}] {event.summary}", severity=event.severity, channel=channel)
        except Exception as e:
            logging.getLogger("sma.monitor").warning(f"Slack notify failed: {e}")

    def run_loop(self, interval: int = 10):
        self._running = True
        while self._running:
            new_events = self.check()
            if new_events:
                self.events.extend(new_events)
                for ev in new_events:
                    print(f"\n⚡ [{ev.severity.upper()}] {ev.summary}")
                    self._notify(ev)
            time.sleep(interval)

    def stop(self):
        self._running = False

    def get_events(self, limit: int = 20) -> list:
        return self.events[-limit:]


monitor = BackgroundMonitor()


def _try_build_chat_agent():
    """Try to build the Strands chat agent. Returns None if LLM not available."""
    try:
        from strands import Agent, tool
        from strands.agent.conversation_manager import SlidingWindowConversationManager
        from agents.prompts import CHAT_PROMPT
        from agents.triage import investigate
        from agents.remediation import REMEDIATION_TOOLS
        from tools import ALL_TOOLS
        from model_provider import get_model, get_trace_attributes

        @tool
        def get_recent_anomalies(limit: int = 10) -> list:
            """Get recent anomaly events detected by the background monitor."""
            events = monitor.get_events(limit)
            return [{"severity": e.severity, "summary": e.summary, "category": e.category,
                     "detection": e.detection_method, "time": e.timestamp} for e in events]

        all_tools = ALL_TOOLS + REMEDIATION_TOOLS + [investigate, get_recent_anomalies]
        seen = set()
        unique = []
        for t in all_tools:
            name = getattr(t, "name", None) or getattr(t, "__name__", id(t))
            if name not in seen:
                seen.add(name)
                unique.append(t)

        agent = Agent(
            model=get_model(),
            system_prompt=CHAT_PROMPT,
            callback_handler=None,  # the default prints raw, unredacted text
            tools=unique,
            conversation_manager=SlidingWindowConversationManager(window_size=20),
            trace_attributes=get_trace_attributes(agent_role="chat"),
        )
        # Quick test — if this fails, LLM is not configured
        return agent
    except Exception as e:
        logging.getLogger("sma").warning(f"Could not build agent: {e}")
        return None


# --- Direct health check (no LLM needed) ---

def direct_health():
    """Print health summary using tools directly — no LLM required."""
    from tools.system import get_system_metrics, get_disk_usage_all

    metrics = get_system_metrics()
    thresholds = load_thresholds()

    def status(key, val):
        crit = thresholds.get(f"{key}.critical", 999)
        warn = thresholds.get(f"{key}.warning", 999)
        if val >= crit:
            return "🔴 CRITICAL"
        if val >= warn:
            return "⚠️  WARNING"
        return "✅ healthy"

    print(f"Node: {metrics['node']}")
    print(f"  CPU:    {metrics['cpu_percent']}%  {status('cpu_percent', metrics['cpu_percent'])}")
    print(f"  Memory: {metrics['memory']['percent']}%  ({metrics['memory']['used_gb']}/{metrics['memory']['total_gb']} GB)  {status('memory_percent', metrics['memory']['percent'])}")
    print(f"  Disk:   {metrics['disk']['percent']}%  ({metrics['disk']['used_gb']}/{metrics['disk']['total_gb']} GB)  {status('disk_percent', metrics['disk']['percent'])}")
    print(f"  Load:   {metrics['load_avg']['1m']} / {metrics['load_avg']['5m']} / {metrics['load_avg']['15m']}  {status('load_per_core', metrics['load_avg']['1m'] / (os.cpu_count() or 1))}")

    # Docker check
    try:
        from tools.docker_tools import get_docker_status
        docker_result = get_docker_status()
        if "error" not in docker_result:
            containers = docker_result.get("containers", [])
            running = [c for c in containers if c["status"] == "running"]
            print(f"\n  Docker: {len(running)} running / {len(containers)} total")
            for c in containers[:5]:
                health = c.get("health", c["status"])
                print(f"    - {c['name']}: {health}")
        else:
            print(f"\n  Docker: {docker_result['error']}")
    except Exception:
        print("\n  Docker: not available")

    # K8s check
    try:
        from tools.kubernetes_tools import get_pod_status
        k8s_result = get_pod_status()
        if "error" not in k8s_result:
            pods = k8s_result.get("pods", [])
            running = [p for p in pods if p["phase"] == "Running"]
            print(f"\n  K8s: {len(running)} running / {len(pods)} total pods")
        else:
            print(f"\n  K8s: {k8s_result['error']}")
    except Exception:
        print("\n  K8s: not available")

    # Anomaly check
    events = monitor.check()
    if events:
        print(f"\n  Active anomalies:")
        for ev in events:
            icon = "🔴" if ev.severity == "critical" else "⚠️" if ev.severity == "warning" else "ℹ️"
            print(f"    {icon} {ev.summary}")
    else:
        print(f"\n  No active anomalies.")


# --- CLI commands ---

def cmd_chat():
    agent = _try_build_chat_agent()
    if not agent:
        print("ERROR: Cannot start chat — no LLM credentials configured.")
        print("Set up one of:")
        print("  - AWS credentials (~/.aws/credentials) for Bedrock")
        print("  - OPENAI_API_KEY env var for OpenAI")
        print("  - ANTHROPIC_API_KEY env var for Anthropic")
        print("\nYou can still use: python main.py health | incidents | monitor")
        sys.exit(1)

    nc = load_yaml("notifications.yaml").get("notifications", {})
    slack_bot_cfg = nc.get("slack_bot_server", {})
    if slack_bot_cfg.get("enabled"):
        from tools.slack_bot import start_slack_server
        start_slack_server(agent=agent, port=slack_bot_cfg.get("port", 3000))

    t = threading.Thread(target=monitor.run_loop, daemon=True)
    t.start()

    print("System Monitoring Agent")
    print("Type 'exit' to quit, /approvals, /approve ID or /reject ID for pending actions.\n")

    while True:
        try:
            user_input = input("> ").strip()
        except (KeyboardInterrupt, EOFError):
            break
        if not user_input:
            continue
        if user_input.lower() in ("exit", "quit", "/quit"):
            break
        handled = handle_cli_command(user_input, by=os.environ.get("USER", "cli"))
        if handled is not None:
            print(f"\n{handled}\n")
            continue
        try:
            response = agent(user_input)
            print(f"\n{redact(str(response))}\n")
        except Exception as e:
            print(f"\nError: {e}\n")
    monitor.stop()


def cmd_health():
    direct_health()


def cmd_incidents():
    events = monitor.check()
    all_events = monitor.get_events(20)
    if not all_events and not events:
        print("No anomalies detected. System looks healthy.")
        return
    for ev in (all_events + events):
        icon = "🔴" if ev.severity == "critical" else "⚠️" if ev.severity == "warning" else "ℹ️"
        print(f"{icon} [{ev.severity.upper()}] {ev.summary}")


def cmd_monitor(slack: bool = False):
    global monitor
    monitor = BackgroundMonitor(notify_slack=slack)
    label = "monitoring + Slack" if slack else "monitoring"
    print(f"Starting continuous {label} (Ctrl+C to stop)...")
    try:
        monitor.run_loop(interval=10)
    except KeyboardInterrupt:
        print("\nStopped.")


def cmd_cluster():
    from cluster.agent import run_cluster_agent
    cluster_id = os.environ.get("CLUSTER_ID", "")
    region_url = os.environ.get("REGION_URL", "")
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--id" and i + 1 < len(args):
            cluster_id = args[i + 1]; i += 2
        elif args[i] == "--region" and i + 1 < len(args):
            region_url = args[i + 1]; i += 2
        else:
            i += 1
    run_cluster_agent(cluster_id=cluster_id, region_url=region_url)


def cmd_region():
    from region.plane import run_region_plane
    region_id = os.environ.get("REGION_ID", "local")
    port = int(os.environ.get("REGION_PORT", "8080"))
    headless = "--headless" in sys.argv
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--id" and i + 1 < len(args):
            region_id = args[i + 1]; i += 2
        elif args[i] == "--port" and i + 1 < len(args):
            port = int(args[i + 1]); i += 2
        else:
            i += 1
    run_region_plane(region_id=region_id, port=port, headless=headless)


def cmd_global():
    from global_plane.plane import run_global_plane
    port = int(os.environ.get("GLOBAL_PORT", "9090"))
    global_id = os.environ.get("GLOBAL_ID", "global")
    headless = "--headless" in sys.argv
    region_urls = {}
    env_regions = os.environ.get("REGION_URLS", "")
    if env_regions:
        try:
            region_urls = json.loads(env_regions)
        except json.JSONDecodeError:
            pass
    args = sys.argv[2:]
    i = 0
    while i < len(args):
        if args[i] == "--port" and i + 1 < len(args):
            port = int(args[i + 1]); i += 2
        elif args[i] == "--id" and i + 1 < len(args):
            global_id = args[i + 1]; i += 2
        elif args[i] == "--regions" and i + 1 < len(args):
            try:
                region_urls = json.loads(args[i + 1])
            except json.JSONDecodeError:
                print(f"Invalid --regions JSON: {args[i + 1]}")
                sys.exit(1)
            i += 2
        else:
            i += 1
    run_global_plane(global_id=global_id, port=port, region_urls=region_urls, headless=headless)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]
    commands = {
        "chat": cmd_chat,
        "health": cmd_health,
        "incidents": cmd_incidents,
        "cluster": cmd_cluster,
        "region": cmd_region,
        "global": cmd_global,
    }

    if cmd == "monitor":
        cmd_monitor(slack="--slack" in sys.argv)
    elif cmd in commands:
        commands[cmd]()
    else:
        print(f"Unknown command: {cmd}\n{__doc__}")
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
