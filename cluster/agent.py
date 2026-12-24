"""Cluster Agent — lightweight edge process that collects, detects, and streams events."""

import os
import socket
import time
import logging

from config_loader import data_path, load_thresholds, load_approved_actions
from detector import AnomalyDetector
from cluster.collectors import WorkloadCollectors
from cluster.event_queue import LocalEventQueue
from cluster.upstream import UpstreamClient
from models import AuditEntry, Event
from plugins.audit import log_action
from plugins.cleanup import clear_old_tmp_files
from plugins.safety import check_safety

logger = logging.getLogger("sma.cluster")


class ClusterAgent:
    """Edge agent: collect metrics → detect anomalies → auto-remediate → stream to region."""

    def __init__(self, cluster_id: str, region_url: str = "", poll_interval: int = 10):
        self.cluster_id = cluster_id
        self.poll_interval = poll_interval
        self.detector = AnomalyDetector(load_thresholds())
        self.workloads = WorkloadCollectors()
        self.queue = LocalEventQueue(db_path=data_path(f"events_{cluster_id}.db"))
        self.upstream = UpstreamClient(region_url, cluster_id) if region_url else None
        self.approved_actions = load_approved_actions().get("auto_approved", [])
        self._running = False
        self._config_version = 0

    def collect_metrics(self) -> dict:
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

    def auto_remediate(self, event: Event) -> str | None:
        """Execute pre-approved local remediation. Returns result or None."""
        if event.category == "disk" and event.severity in ("critical", "warning"):
            if "clear_tmp_files" in self.approved_actions:
                action, reason = check_safety("clear_tmp_files", {})
                if action != "proceed":
                    logger.info(reason)
                    return None
                result = f"Cleared {clear_old_tmp_files()}MB of old temp files"
                log_action(AuditEntry(action="clear_tmp_files", target=self.cluster_id,
                                      initiated_by="agent:cluster", result="success", details=result))
                return result
        return None

    def flush_to_region(self):
        """Send pending events to region plane."""
        if not self.upstream:
            return
        pending = self.queue.pending(limit=50)
        if not pending:
            return
        sent_ids = self.upstream.send_batch(pending)
        if sent_ids:
            self.queue.mark_sent(sent_ids)
            logger.info(f"Flushed {len(sent_ids)} events to region")

    def check_config_update(self):
        """Pull config updates from region plane."""
        if not self.upstream:
            return
        new_config = self.upstream.get_config(self._config_version)
        if new_config:
            self._config_version = new_config.get("version", 0)
            if "thresholds" in new_config:
                self.detector.thresholds = new_config["thresholds"]
            if "approved_actions" in new_config:
                self.approved_actions = new_config["approved_actions"]
            logger.info(f"Config updated to version {self._config_version}")

    def run(self):
        """Main loop."""
        self._running = True
        logger.info(f"Cluster agent '{self.cluster_id}' starting (poll={self.poll_interval}s)")

        heartbeat_counter = 5  # heartbeat on the first cycle, then every 6th

        while self._running:
            try:
                # Collect + detect
                metrics = self.collect_metrics()
                events = self.detector.check(metrics)
                events += self.workloads.collect(self.detector.thresholds)

                for event in events:
                    event.source.cluster = self.cluster_id
                    print(f"⚡ [{event.severity.upper()}] {event.summary}")

                    # Auto-remediate if possible
                    result = self.auto_remediate(event)
                    if result:
                        event.remediation = {"action_taken": "auto_remediated", "detail": result}
                        print(f"  🔧 Auto-remediated: {result}")

                    # Queue for region
                    self.queue.push(event)

                # Flush to region every cycle
                self.flush_to_region()

                # Heartbeat + config check every 6 cycles (~60s)
                heartbeat_counter += 1
                if heartbeat_counter >= 6:
                    heartbeat_counter = 0
                    if self.upstream:
                        pending = self.queue.count_pending()
                        status = "degraded" if pending > 100 else "healthy"
                        self.upstream.heartbeat(status=status, pending_events=pending)
                    self.check_config_update()
                    self.queue.cleanup()

            except Exception as e:
                logger.error(f"Cluster agent error: {e}")

            time.sleep(self.poll_interval)

    def stop(self):
        self._running = False


def run_cluster_agent(cluster_id: str = "", region_url: str = "", poll_interval: int = 0):
    """Entry point for running a cluster agent."""
    cid = cluster_id or os.environ.get("CLUSTER_ID") or f"cluster-{socket.gethostname()}"
    url = region_url or os.environ.get("REGION_URL", "")
    interval = poll_interval or int(os.environ.get("POLL_INTERVAL", "10"))

    agent = ClusterAgent(cluster_id=cid, region_url=url, poll_interval=interval)

    print(f"Cluster Agent: {cid}")
    print(f"Region URL: {url or '(standalone — no region plane)'}")
    print(f"Poll interval: {interval}s")
    print("Ctrl+C to stop.\n")

    try:
        agent.run()
    except KeyboardInterrupt:
        agent.stop()
        print("\nCluster agent stopped.")
