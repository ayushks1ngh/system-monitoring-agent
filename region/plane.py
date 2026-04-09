"""Region Plane — aggregates clusters, runs agents, correlates incidents."""

import os
import time
import logging
import threading

from strands import Agent, tool
from strands.agent.conversation_manager import SlidingWindowConversationManager

from agents.prompts import CHAT_PROMPT, TRIAGE_PROMPT, DIAGNOSTICS_PROMPT, REMEDIATION_PROMPT
from agents.triage import investigate
from agents.remediation import REMEDIATION_TOOLS
from tools import ALL_TOOLS
from model_provider import get_model
from region.aggregator import EventAggregator
from region.correlator import CorrelationEngine, CorrelatedIncident
from region.api import RegionAPIHandler, ReusableThreadingHTTPServer
from plugins.secrets_scanner import redact
from plugins.metrics import events_processed, active_clusters, active_incidents

logger = logging.getLogger("sma.region")


class RegionPlane:
    """Region plane: aggregates cluster events, runs AI agents, serves API."""

    def __init__(self, region_id: str = "local", api_port: int = 8080):
        self.region_id = region_id
        self.api_port = api_port
        self.aggregator = EventAggregator()
        self.correlator = CorrelationEngine()
        self.incidents: list[CorrelatedIncident] = []
        self._running = False

        # Wire up API handler
        RegionAPIHandler.aggregator = self.aggregator
        RegionAPIHandler.incidents = self.incidents

    def _build_triage_agent(self) -> Agent:
        return Agent(model=get_model(), system_prompt=TRIAGE_PROMPT, tools=ALL_TOOLS + [investigate])

    def _build_chat_agent(self) -> Agent:
        @tool
        def get_cluster_health() -> dict:
            """Get health status of all connected cluster agents."""
            return self.aggregator.get_cluster_health()

        @tool
        def get_recent_incidents(limit: int = 10) -> list:
            """Get recent correlated incidents across clusters."""
            return [
                {"summary": i.primary.summary, "severity": i.primary.severity,
                 "related_count": len(i.related), "clusters_affected": list(set(
                     [i.primary.source.cluster] + [r.source.cluster for r in i.related]
                 ))}
                for i in self.incidents[-limit:]
            ]

        all_tools = ALL_TOOLS + REMEDIATION_TOOLS + [
            investigate, get_cluster_health, get_recent_incidents,
        ]
        seen = set()
        unique = []
        for t in all_tools:
            name = getattr(t, "name", None) or getattr(t, "__name__", id(t))
            if name not in seen:
                seen.add(name)
                unique.append(t)

        return Agent(
            model=get_model(),
            system_prompt=CHAT_PROMPT + f"\n\nYou are the region plane agent for region '{self.region_id}'. "
                          "You have visibility across all clusters in this region. "
                          "Use get_cluster_health to see connected clusters and "
                          "get_recent_incidents for cross-cluster correlated incidents.",
            tools=unique,
            conversation_manager=SlidingWindowConversationManager(window_size=20),
        )

    def _start_api_server(self):
        """Start the HTTP API server in a background thread."""
        server = ReusableThreadingHTTPServer(("0.0.0.0", self.api_port), RegionAPIHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        logger.info(f"Region API server listening on port {self.api_port}")

    def _wire_chat_agent(self):
        """Try to build chat agent and attach to API handler."""
        try:
            agent = self._build_chat_agent()
            agent("ping")  # test LLM
            RegionAPIHandler.chat_agent = agent
            logger.info("Chat agent wired to API")
        except Exception as e:
            logger.warning(f"Chat agent not available for API: {e}")

    def _process_events_loop(self):
        """Background loop: drain events, correlate, triage."""
        triage = None
        llm_available = False
        try:
            triage = self._build_triage_agent()
            # Test if LLM actually works
            triage("ping")
            llm_available = True
            logger.info("LLM available — AI triage enabled")
        except Exception as e:
            llm_available = False
            logger.warning(f"LLM not available — running without AI triage: {e}")

        while self._running:
            try:
                events = self.aggregator.drain()
                if not events:
                    time.sleep(2)
                    continue

                # Cross-cluster correlation (no LLM needed)
                correlated = self.correlator.correlate(events)
                if correlated:
                    self.incidents.extend(correlated)
                    active_incidents.set(len(self.incidents))
                    for incident in correlated:
                        print(f"🔗 Correlated incident: {incident.primary.summary} "
                              f"({1 + len(incident.related)} events)")

                # Track metrics
                for event in events:
                    events_processed.labels(severity=event.severity, category=event.category).inc()
                cluster_count = len(self.aggregator.get_cluster_health())
                active_clusters.set(cluster_count)

                # AI triage only if LLM is available
                if not llm_available:
                    continue

                correlated_ids = set()
                for inc in correlated:
                    correlated_ids.add(inc.primary.event_id)
                    for r in inc.related:
                        correlated_ids.add(r.event_id)

                for event in events:
                    if event.event_id in correlated_ids:
                        continue
                    if event.severity in ("critical", "warning"):
                        try:
                            triage(event.to_prompt())
                        except Exception as e:
                            logger.error(f"Triage failed for {event.event_id}: {e}")

            except Exception as e:
                logger.error(f"Event processing error: {e}")
                time.sleep(5)

    def run_headless(self):
        """Run region plane without CLI (API + event processing only)."""
        self._running = True
        self._start_api_server()
        self._wire_chat_agent()

        print(f"Region Plane: {self.region_id}")
        print(f"API: http://0.0.0.0:{self.api_port}")
        print("Waiting for cluster agents to connect...\n")

        # Event processing in background
        proc_thread = threading.Thread(target=self._process_events_loop, daemon=True)
        proc_thread.start()

        try:
            while self._running:
                time.sleep(1)
        except KeyboardInterrupt:
            self._running = False
            print("\nRegion plane stopped.")

    def run_with_chat(self):
        """Run region plane with interactive CLI."""
        self._running = True
        self._start_api_server()
        self._wire_chat_agent()

        proc_thread = threading.Thread(target=self._process_events_loop, daemon=True)
        proc_thread.start()

        agent = self._build_chat_agent()

        print(f"Region Plane: {self.region_id}")
        print(f"API: http://0.0.0.0:{self.api_port}")
        print("Type 'exit' to quit.\n")

        while True:
            try:
                user_input = input("> ").strip()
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


def run_region_plane(region_id: str = "", port: int = 8080, headless: bool = False):
    """Entry point for running the region plane."""
    rid = region_id or os.environ.get("REGION_ID", "local")
    p = port or int(os.environ.get("REGION_PORT", "8080"))

    plane = RegionPlane(region_id=rid, api_port=p)

    if headless:
        plane.run_headless()
    else:
        plane.run_with_chat()
