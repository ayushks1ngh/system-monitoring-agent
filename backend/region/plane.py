"""Region Plane — aggregates clusters, runs agents, correlates incidents."""

import collections
import os
import queue
import time
import logging
import threading

from strands import Agent, tool
from strands.agent.conversation_manager import SlidingWindowConversationManager

from agents.prompts import CHAT_PROMPT
from agents.triage import build_diagnostics_agent, build_triage_agent, investigate
from agents.remediation import REMEDIATION_TOOLS
from tools import ALL_TOOLS
from model_provider import get_model, ping_model
from region.aggregator import EventAggregator
from region.correlator import CorrelationEngine, CorrelatedIncident
from region.api import ConfigStore, RegionAPIHandler, ReusableThreadingHTTPServer
from plugins.secrets_scanner import redact
from plugins.alerts import send_incident_alert
from plugins.approvals import handle_cli_command
from plugins.auth import bind_host
from tools.incident_store import load_open_incidents, resolve_incident, save_incident, set_root_cause
from plugins.metrics import (active_clusters, active_incidents, events_processed,
                             investigation_duration, investigations_total)

logger = logging.getLogger("sma.region")
MODEL_RETRY_SECONDS = float(os.environ.get("SMA_MODEL_RETRY_SECONDS", "300"))


class RegionPlane:
    """Region plane: aggregates cluster events, runs AI agents, serves API."""

    def __init__(self, region_id: str = "local", api_port: int = 8080):
        self.region_id = region_id
        self.api_port = api_port
        self.aggregator = EventAggregator()
        self.correlator = CorrelationEngine()
        self.incidents: list[CorrelatedIncident] = self._restore_incidents()
        active_incidents.set(len(self.incidents))
        self._to_alert: queue.Queue = queue.Queue(maxsize=200)
        self._to_triage: collections.deque = collections.deque(maxlen=20)
        self._model_ready = threading.Event()
        self._running = False

        # Wire up API handler
        RegionAPIHandler.aggregator = self.aggregator
        RegionAPIHandler.incidents = self.incidents
        RegionAPIHandler.config_store = ConfigStore()
        RegionAPIHandler.chat_agent = None
        RegionAPIHandler.investigate_fn = None

    def _restore_incidents(self) -> list[CorrelatedIncident]:
        restored = []
        for data in load_open_incidents(self.region_id):
            try:
                restored.append(CorrelatedIncident.from_dict(data))
            except (KeyError, TypeError, IndexError) as e:
                logger.warning(f"Skipping unreadable stored incident: {e}")
        return restored

    def _record(self, incident: CorrelatedIncident):
        p = incident.primary
        save_incident(incident.incident_id, incident.severity, p.category, p.summary,
                      cluster=p.source.cluster, region=self.region_id, details=incident.to_dict())

    def _build_triage_agent(self) -> Agent:
        return build_triage_agent()

    def _build_chat_agent(self) -> Agent:
        @tool
        def get_cluster_health() -> dict:
            """Get health status of all connected cluster agents."""
            return self.aggregator.get_cluster_health()

        @tool
        def get_recent_incidents(limit: int = 10) -> list:
            """Get recent correlated incidents across clusters."""
            return [
                {"id": i.incident_id, "summary": i.primary.summary, "severity": i.severity,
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
            callback_handler=None,
            conversation_manager=SlidingWindowConversationManager(window_size=20),
        )

    def _start_api_server(self):
        """Start the HTTP API server in a background thread."""
        server = ReusableThreadingHTTPServer((bind_host(), self.api_port), RegionAPIHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        logger.info(f"Region API server listening on port {self.api_port}")

    def _connect_model_loop(self):
        """Turn AI features on once the model answers, however late that is."""
        while self._running:
            try:
                ping_model()
                RegionAPIHandler.chat_agent = self._build_chat_agent()
                RegionAPIHandler.investigate_fn = staticmethod(self._investigate_incident)
                self._model_ready.set()
                print("AI model connected: chat and triage are on")
                return
            except Exception as e:
                logger.warning(f"AI model not available, retrying in {MODEL_RETRY_SECONDS:g}s: {e}")
            time.sleep(MODEL_RETRY_SECONDS)

    def _investigate_incident(self, incident_id: str) -> str:
        incident = next((i for i in self.incidents if i.incident_id == incident_id), None)
        if incident is None:
            return f"Incident {incident_id} is no longer open."
        return str(build_diagnostics_agent()(f"Investigate this incident:\n{incident.to_prompt()}"))

    def _process_events_loop(self):
        """Background loop: drain events, correlate, store. Never waits on a model or on Slack."""
        while self._running:
            try:
                for incident in self.correlator.expire(self.incidents):
                    resolve_incident(incident.incident_id, f"Closed by {incident.closed_by}" if incident.closed_by
                                     else "Closed automatically: no events for 1 hour")
                events = self.aggregator.drain()
                for incident in self.correlator.absorb(events, self.incidents):
                    self._record(incident)
                    print(f"🔗 Incident: {incident.primary.summary} ({1 + len(incident.related)} events)")
                    if not incident.alerted:
                        incident.alerted = True
                        try:
                            self._to_alert.put_nowait(incident)
                        except queue.Full:
                            logger.error(f"Alert queue full; no alert for {incident.incident_id}")
                        self._to_triage.append(incident)

                for event in events:
                    events_processed.labels(severity=event.severity, category=event.category).inc()
                active_incidents.set(len(self.incidents))
                active_clusters.set(len(self.aggregator.get_cluster_health()))
                time.sleep(2)
            except Exception as e:
                logger.error(f"Event processing error: {e}")
                time.sleep(5)

    def _alert_loop(self):
        """Alert on each new incident. Separate from triage, so a slow model never delays an alert."""
        while self._running:
            try:
                incident = self._to_alert.get(timeout=2)
            except queue.Empty:
                continue
            try:
                send_incident_alert(incident.incident_id, incident.severity, incident.primary.summary,
                                    self._describe(incident))
            except Exception as e:
                logger.error(f"Alert failed for {incident.incident_id}: {e}")

    @staticmethod
    def _describe(incident: CorrelatedIncident) -> str:
        return incident.to_prompt() if incident.related else incident.primary.to_prompt()

    def _triage_loop(self):
        """Run AI triage on new incidents. Until the model connects, the newest ones wait."""
        while self._running:
            if not self._model_ready.wait(timeout=2):
                continue
            try:
                incident = self._to_triage.popleft()
            except IndexError:
                time.sleep(1)
                continue
            if incident not in self.incidents:  # closed while waiting
                continue
            start = time.time()
            try:
                analysis = redact(str(self._build_triage_agent()(self._describe(incident))))
                set_root_cause(incident.incident_id, analysis)
                incident.analysis = analysis
                investigations_total.labels(result="success").inc()
            except Exception as e:
                investigations_total.labels(result="error").inc()
                logger.error(f"Triage failed for {incident.incident_id}: {e}")
            investigation_duration.observe(time.time() - start)

    def _start_workers(self):
        for loop in (self._process_events_loop, self._alert_loop, self._triage_loop, self._connect_model_loop):
            threading.Thread(target=loop, daemon=True).start()

    def run_headless(self):
        """Run region plane without CLI (API + event processing only)."""
        self._running = True
        self._start_api_server()
        self._start_workers()

        print(f"Region Plane: {self.region_id}")
        print(f"API: http://0.0.0.0:{self.api_port}")
        print("Waiting for cluster agents to connect...\n")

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
        self._start_workers()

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
            handled = handle_cli_command(user_input, by=os.environ.get("USER", "cli"))
            if handled is not None:
                print(f"\n{handled}\n")
                continue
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
