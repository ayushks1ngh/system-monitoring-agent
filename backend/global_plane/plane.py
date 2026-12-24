"""Global Plane — cross-region correlation, capacity planning, postmortems, dashboard."""

import os
import json
import time
import logging
import threading

from strands import Agent, tool
from strands.agent.conversation_manager import SlidingWindowConversationManager

from agents.prompts import CHAT_PROMPT, CAPACITY_PROMPT, POSTMORTEM_PROMPT
from global_plane.region_client import RegionClient
from global_plane.correlator import CrossRegionCorrelator, GlobalIncident
from global_plane.api import GlobalAPIHandler, ReusableThreadingHTTPServer
from plugins.auth import bind_host
from plugins.secrets_scanner import redact
from config_loader import load_thresholds, load_approved_actions
from model_provider import get_model

logger = logging.getLogger("sma.global")


class GlobalPlane:
    """Global plane: polls regions, correlates cross-region incidents, serves API + chat."""

    def __init__(self, global_id: str = "global", api_port: int = 9090,
                 region_urls: dict[str, str] = None):
        self.global_id = global_id
        self.api_port = api_port
        self.regions: dict[str, RegionClient] = {}
        self.correlator = CrossRegionCorrelator()
        self.global_incidents: list[GlobalIncident] = []
        self._region_health: dict[str, dict] = {}
        self._running = False

        for rid, url in (region_urls or {}).items():
            self.regions[rid] = RegionClient(rid, url)

    # --- Tools for the chat agent ---

    def _make_tools(self):

        regions_ref = self.regions
        health_ref = self._region_health
        incidents_ref = self.global_incidents
        correlator_ref = self.correlator

        @tool
        def get_global_health() -> dict:
            """Get health status across all regions and their clusters."""
            return health_ref.copy()

        @tool
        def get_region_detail(region_id: str) -> dict:
            """Get detailed health and cluster info for a specific region."""
            client = regions_ref.get(region_id)
            if not client:
                return {"error": f"Unknown region: {region_id}. Known: {list(regions_ref.keys())}"}
            health = client.get_health()
            clusters = client.get_clusters()
            return {"health": health, "clusters": clusters}

        @tool
        def get_cross_region_incidents(limit: int = 10) -> list:
            """Get recent incidents that span multiple regions."""
            return [
                {"id": gi.incident_id, "summary": gi.summary, "severity": gi.severity,
                 "regions": gi.regions_affected, "event_count": len(gi.events)}
                for gi in incidents_ref[-limit:]
            ]

        @tool
        def get_all_incidents(limit: int = 20) -> list:
            """Get recent incidents from all regions."""
            all_inc = []
            for rid, client in regions_ref.items():
                incs = client.get_incidents(limit=limit)
                all_inc.extend(incs)
            all_inc.sort(key=lambda x: x.get("severity", ""), reverse=True)
            return all_inc[:limit]

        @tool
        def push_config_to_regions(thresholds: dict = None, approved_actions: list = None) -> dict:
            """Push configuration updates to all region planes."""
            config = {}
            if thresholds:
                config["thresholds"] = thresholds
            if approved_actions is not None:
                config["approved_actions"] = approved_actions
            results = {}
            for rid, client in regions_ref.items():
                results[rid] = client.push_config(config)
            return results

        @tool
        def generate_postmortem(incident_summary: str) -> str:
            """Generate a postmortem report for a resolved incident.
            Pass the incident summary or ID."""
            postmortem_agent = Agent(model=get_model(), system_prompt=POSTMORTEM_PROMPT, tools=[get_all_incidents],
                                     callback_handler=None)
            result = postmortem_agent(
                f"Generate a postmortem for this incident: {incident_summary}\n"
                "Use get_all_incidents to gather the event data."
            )
            return str(result)

        @tool
        def get_capacity_forecast() -> str:
            """Get capacity forecast across all regions based on current health data."""
            capacity_agent = Agent(model=get_model(), system_prompt=CAPACITY_PROMPT, tools=[get_global_health, get_region_detail],
                                   callback_handler=None)
            result = capacity_agent(
                "Analyze current health data across all regions and provide a capacity forecast. "
                "Check each region's health and identify resources approaching limits."
            )
            return str(result)

        return [get_global_health, get_region_detail, get_cross_region_incidents,
                get_all_incidents, push_config_to_regions, generate_postmortem,
                get_capacity_forecast]

    def _build_chat_agent(self) -> Agent:
        tools = self._make_tools()
        return Agent(
            model=get_model(),
            system_prompt=CHAT_PROMPT + "\n\nYou are the GLOBAL plane agent. "
                          "You have visibility across ALL regions. "
                          "Use get_global_health for a fleet overview, "
                          "get_region_detail to drill into a region, "
                          "get_cross_region_incidents for multi-region issues, "
                          "get_capacity_forecast for capacity planning, "
                          "and generate_postmortem for incident reports.",
            tools=tools,
            callback_handler=None,
            conversation_manager=SlidingWindowConversationManager(window_size=20),
        )

    # --- Background loops ---

    def _poll_regions_loop(self):
        """Poll all regions for health and incidents every 30s."""
        while self._running:
            for rid, client in self.regions.items():
                health = client.get_health()
                if health:
                    self._region_health[rid] = health

                incidents = client.get_incidents()
                if incidents:
                    self.correlator.ingest(rid, incidents)

            # Cross-region correlation (each region incident is counted once)
            new_globals = self.correlator.correlate()
            if new_globals:
                self.global_incidents.extend(new_globals)
                for gi in new_globals:
                    logger.info(f"🌐 Cross-region incident: {gi.summary} "
                                f"(regions: {', '.join(gi.regions_affected)})")
                    print(f"\n🌐 [{gi.severity.upper()}] {gi.summary} "
                          f"(regions: {', '.join(gi.regions_affected)})")

            time.sleep(30)

    def _start_api_server(self):
        """Start the global API server."""
        health_ref = self._region_health
        incidents_ref = self.global_incidents
        regions_ref = self.regions

        def get_health():
            total = len(regions_ref)
            connected = sum(1 for c in regions_ref.values() if c.connected)
            return {
                "global_status": "healthy" if connected == total else "degraded",
                "regions_total": total,
                "regions_connected": connected,
                "regions": health_ref,
                "cross_region_incidents": len(incidents_ref),
            }

        def get_incidents():
            return {
                "global_incidents": [
                    {"id": gi.incident_id, "summary": gi.summary, "severity": gi.severity,
                     "regions": gi.regions_affected, "event_count": len(gi.events)}
                    for gi in incidents_ref[-50:]
                ]
            }

        def get_regions():
            return {
                rid: {"url": c.url, "connected": c.connected}
                for rid, c in regions_ref.items()
            }

        def get_config():
            return {
                "thresholds": load_thresholds(),
                "approved_actions": load_approved_actions(),
            }

        def update_config(body):
            results = {rid: client.push_config(body) for rid, client in regions_ref.items()}
            return {"ok": all(results.values()),
                    "pushed_to": [r for r, ok in results.items() if ok],
                    "failed": [r for r, ok in results.items() if not ok]}

        chat = None
        try:
            chat_agent = self._build_chat_agent()
            chat_lock = threading.Lock()  # a Strands agent handles one request at a time

            def chat(query):
                with chat_lock:
                    return redact(str(chat_agent(query)))
        except Exception as e:
            logger.warning(f"Chat agent not available: {e}")

        # staticmethod: a plain function on the class would be called with the handler as self
        GlobalAPIHandler.get_health_fn = staticmethod(get_health)
        GlobalAPIHandler.get_incidents_fn = staticmethod(get_incidents)
        GlobalAPIHandler.get_regions_fn = staticmethod(get_regions)
        GlobalAPIHandler.get_config_fn = staticmethod(get_config)
        GlobalAPIHandler.update_config_fn = staticmethod(update_config)
        GlobalAPIHandler.chat_fn = staticmethod(chat) if chat else None

        server = ReusableThreadingHTTPServer((bind_host(), self.api_port), GlobalAPIHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        logger.info(f"Global API server on port {self.api_port}")

    # --- Run modes ---

    def run_headless(self):
        self._running = True
        self._start_api_server()

        print(f"Global Plane: {self.global_id}")
        print(f"API: http://0.0.0.0:{self.api_port}")
        print(f"Regions: {list(self.regions.keys()) or '(none configured)'}")
        print("Polling regions every 30s...\n")

        poll_thread = threading.Thread(target=self._poll_regions_loop, daemon=True)
        poll_thread.start()

        try:
            while self._running:
                time.sleep(1)
        except KeyboardInterrupt:
            self._running = False
            print("\nGlobal plane stopped.")

    def run_with_chat(self):
        self._running = True
        self._start_api_server()

        poll_thread = threading.Thread(target=self._poll_regions_loop, daemon=True)
        poll_thread.start()

        agent = self._build_chat_agent()

        print(f"Global Plane: {self.global_id}")
        print(f"API: http://0.0.0.0:{self.api_port}")
        print(f"Regions: {list(self.regions.keys()) or '(none configured)'}")
        print("Type 'exit' to quit.\n")

        while True:
            try:
                user_input = input("global> ").strip()
            except (KeyboardInterrupt, EOFError):
                break
            if not user_input:
                continue
            if user_input.lower() in ("exit", "quit", "/quit"):
                break
            try:
                response = agent(user_input)
                print(f"\n{redact(str(response))}\n")
            except Exception as e:
                print(f"\nError: {e}\n")

        self._running = False

    def stop(self):
        self._running = False


def run_global_plane(global_id: str = "global", port: int = 9090,
                     region_urls: dict[str, str] = None, headless: bool = False):
    """Entry point for running the global plane."""
    plane = GlobalPlane(global_id=global_id, api_port=port, region_urls=region_urls or {})
    if headless:
        plane.run_headless()
    else:
        plane.run_with_chat()
