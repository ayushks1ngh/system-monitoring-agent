"""Region Plane HTTP API — receives events from cluster agents, serves dashboard."""

import json
import time
import logging
import socketserver
import threading
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

from models import Event
from region.aggregator import EventAggregator
from config_loader import load_thresholds, load_approved_actions
from plugins.auth import check_cluster_auth, check_user_auth

logger = logging.getLogger("sma.region.api")


class ReusableThreadingHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


class RegionAPIHandler(BaseHTTPRequestHandler):
    """HTTP API for the region plane."""

    aggregator: EventAggregator = None
    config_version: int = 1
    incidents: list = []
    chat_agent = None  # Set by RegionPlane if LLM available

    def do_POST(self):
        path = urlparse(self.path).path
        body = self._read_body()

        # Cluster endpoints require cluster auth
        if path in ("/api/v1/events", "/api/v1/events/batch", "/api/v1/heartbeat"):
            if not check_cluster_auth(self.headers):
                self._respond(401, {"error": "Unauthorized"})
                return
        elif not check_user_auth(self.headers):
            self._respond(401, {"error": "Unauthorized"})
            return

        if path == "/api/v1/events":
            self._handle_event(body)
        elif path == "/api/v1/events/batch":
            self._handle_batch(body)
        elif path == "/api/v1/heartbeat":
            self._handle_heartbeat(body)
        elif path == "/api/v1/config/update":
            self._handle_config_update(body)
        elif path == "/api/v1/chat":
            self._handle_chat(body)
        else:
            self._respond(404, {"error": "Not found"})

    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
        self.end_headers()

    def do_GET(self):
        path = urlparse(self.path).path
        params = parse_qs(urlparse(self.path).query)

        # Health/readyz are unauthenticated (for k8s probes)
        if path == "/healthz":
            self._respond(200, {"status": "ok"})
            return
        if path == "/readyz":
            self._handle_readyz()
            return
        if path == "/" or path == "/dashboard":
            self._serve_dashboard()
            return
        if path == "/metrics":
            self._serve_metrics()
            return

        # All other GET endpoints require user auth
        if not check_user_auth(self.headers):
            self._respond(401, {"error": "Unauthorized"})
            return

        if path == "/api/v1/config":
            self._handle_get_config(params)
        elif path == "/api/v1/health":
            self._handle_health()
        elif path == "/api/v1/clusters":
            self._handle_clusters()
        elif path == "/api/v1/incidents":
            self._handle_incidents(params)
        elif path == "/api/v1/system/metrics":
            self._handle_system_metrics()
        elif path == "/api/v1/audit":
            self._handle_audit(params)
        else:
            self._respond(404, {"error": "Not found"})

    def _handle_event(self, body: dict):
        cluster_id = body.get("cluster_id")
        event_data = body.get("event")
        if not cluster_id or not event_data or not isinstance(event_data, dict):
            self._respond(400, {"error": "Missing cluster_id or event"})
            return
        if not event_data.get("event_id") or not event_data.get("severity"):
            self._respond(400, {"error": "Event must have event_id and severity"})
            return
        try:
            event = Event.from_json(json.dumps(event_data))
            self.aggregator.ingest(cluster_id, event)
            self._respond(200, {"ok": True})
        except Exception as e:
            self._respond(400, {"error": str(e)})

    def _handle_batch(self, body: dict):
        cluster_id = body.get("cluster_id", "unknown")
        events_data = body.get("events", [])
        count = 0
        for ed in events_data:
            try:
                event = Event.from_json(json.dumps(ed))
                self.aggregator.ingest(cluster_id, event)
                count += 1
            except Exception:
                continue
        self._respond(200, {"ok": True, "accepted": count})

    def _handle_heartbeat(self, body: dict):
        cluster_id = body.get("cluster_id", "unknown")
        status = body.get("status", "unknown")
        pending = body.get("pending_events", 0)
        self.aggregator.update_heartbeat(cluster_id, status, pending)
        self._respond(200, {"ok": True})

    def _handle_get_config(self, params: dict):
        client_version = int(params.get("version", [0])[0])
        if client_version >= self.config_version:
            self._respond(200, {"version": self.config_version})
            return
        self._respond(200, {
            "version": self.config_version,
            "thresholds": load_thresholds(),
            "approved_actions": load_approved_actions().get("auto_approved", []),
        })

    def _handle_health(self):
        clusters = self.aggregator.get_cluster_health()
        total = len(clusters)
        healthy = sum(1 for c in clusters.values() if c["status"] == "healthy")
        self._respond(200, {
            "region_status": "healthy" if healthy == total else "degraded",
            "clusters_total": total,
            "clusters_healthy": healthy,
            "clusters": clusters,
            "active_incidents": len(self.incidents),
        })

    def _handle_clusters(self):
        self._respond(200, {"clusters": self.aggregator.get_cluster_health()})

    def _handle_incidents(self, params=None):
        user = (params or {}).get("user", [None])[0]
        incidents_data = [
            {"summary": i.primary.summary, "severity": i.primary.severity,
             "related_count": len(i.related),
             "service": i.primary.source.service,
             "namespace": i.primary.source.pod,
             "probable_root": i.probable_root.summary if i.probable_root else ""}
            for i in self.incidents[-50:]
        ]
        # Filter by team scope if user provided
        if user:
            from plugins.tenancy import filter_for_user
            incidents_data = filter_for_user(user, incidents_data,
                                             namespace_key="namespace", service_key="service")
        self._respond(200, {"incidents": incidents_data})

    def _handle_config_update(self, body: dict):
        """Accept config push from global plane."""
        if "thresholds" in body:
            self.config_version += 1
        self._respond(200, {"ok": True, "version": self.config_version})

    def _handle_chat(self, body: dict):
        query = body.get("query", "")
        if not query:
            self._respond(400, {"error": "Missing 'query' field"})
            return
        if not self.chat_agent:
            self._respond(503, {"error": "LLM not available. Configure AWS credentials."})
            return
        try:
            from plugins.secrets_scanner import redact
            response = self.chat_agent(query)
            self._respond(200, {"response": redact(str(response))})
        except Exception as e:
            self._respond(500, {"error": str(e)})

    def _handle_system_metrics(self):
        try:
            from tools.system import get_system_metrics
            self._respond(200, get_system_metrics())
        except Exception as e:
            self._respond(500, {"error": str(e)})

    def _handle_audit(self, params=None):
        limit = int((params or {}).get("limit", [50])[0])
        from plugins.audit import get_recent_actions
        self._respond(200, {"entries": get_recent_actions(limit=limit)})

    def _handle_readyz(self):
        clusters = self.aggregator.get_cluster_health()
        healthy = all(c.get("status") == "healthy" for c in clusters.values()) if clusters else True
        code = 200 if healthy else 503
        self._respond(code, {"ready": healthy, "clusters": len(clusters)})

    def _serve_dashboard(self):
        import os
        html_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard", "index.html")
        if not os.path.exists(html_path):
            self._respond(404, {"error": "Dashboard not found"})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        with open(html_path, "rb") as f:
            self.wfile.write(f.read())

    def _serve_metrics(self):
        from plugins.metrics import get_metrics_text
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.end_headers()
        self.wfile.write(get_metrics_text())

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        raw = self.rfile.read(length).decode()
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def _respond(self, status: int, data: dict):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, format, *args):
        logger.debug(format, *args)
