"""Region Plane HTTP API — receives events from cluster agents, serves dashboard."""

import json
import os
import logging
import socketserver
import threading
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, unquote, urlparse

from models import AuditEntry, Event
from region.aggregator import EventAggregator
from config_loader import data_path, flatten_thresholds, load_thresholds, load_approved_actions
from plugins import approvals, auth, safety
from plugins.audit import log_action
from plugins.auth import check_cluster_auth, check_user_auth, send_cors_headers

logger = logging.getLogger("sma.region.api")


class ReusableThreadingHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


class ConfigStore:
    """Effective cluster config: files in config/ plus overrides pushed by the global plane.

    Overrides and their version are saved to disk, so a restart never moves the version
    backwards (cluster agents ignore versions they have already seen).
    """

    def __init__(self):
        self._path = data_path("config_overrides.json")
        self._lock = threading.Lock()
        self._data = {"version": 1, "thresholds": {}, "approved_actions": None}
        if os.path.exists(self._path):
            with open(self._path) as f:
                self._data.update(json.load(f))
        safety.set_auto_approved(self._data["approved_actions"])

    def effective(self) -> dict:
        with self._lock:
            actions = self._data["approved_actions"]
            return {
                "version": self._data["version"],
                "thresholds": {**load_thresholds(), **self._data["thresholds"]},
                "approved_actions": load_approved_actions().get("auto_approved", [])
                if actions is None else actions,
            }

    def update(self, body: dict) -> int:
        """Validate and store overrides. Raises ValueError on bad input."""
        thresholds = body.get("thresholds")
        actions = body.get("approved_actions")
        if thresholds is None and actions is None:
            raise ValueError("Provide 'thresholds' and/or 'approved_actions'")
        if thresholds is not None and not isinstance(thresholds, dict):
            raise ValueError("'thresholds' must be an object")
        flat = flatten_thresholds(thresholds or {})
        if actions is not None:
            # A push may narrow the locally approved list, never widen it.
            allowed = load_approved_actions().get("auto_approved", [])
            if not isinstance(actions, list) or any(a not in allowed for a in actions):
                raise ValueError(f"'approved_actions' must be a subset of {allowed}")
        with self._lock:
            new = dict(self._data, version=self._data["version"] + 1)
            new["thresholds"] = {**self._data["thresholds"], **flat}
            if actions is not None:
                new["approved_actions"] = actions
            tmp = self._path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(new, f)
            os.replace(tmp, self._path)
            self._data = new
            safety.set_auto_approved(new["approved_actions"])
            return new["version"]


class RegionAPIHandler(BaseHTTPRequestHandler):
    """HTTP API for the region plane."""

    timeout = 30  # drop connections that stall

    aggregator: EventAggregator = None
    config_store: ConfigStore = None
    incidents: list = []
    chat_agent = None  # Set by RegionPlane if LLM available
    investigate_fn = None  # Set by RegionPlane if LLM available
    chat_lock = threading.Lock()  # a Strands agent handles one request at a time

    def do_POST(self):
        path = urlparse(self.path).path
        raw = auth.read_raw_body(self)
        if raw is None:
            self._respond(413, {"error": "Request body too large or malformed"})
            return
        if path == "/slack/actions":  # authenticated by Slack's request signature
            from tools.slack_bot import handle_interaction
            self._respond(*handle_interaction(self.headers, raw, self.investigate_fn))
            return
        body = self._parse(raw)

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
        elif path.startswith("/api/v1/approvals/"):
            self._handle_approval(path)
        elif path.startswith("/api/v1/incidents/") and path.endswith("/close"):
            self._handle_close_incident(unquote(path.split("/")[4]))
        else:
            self._respond(404, {"error": "Not found"})

    def do_OPTIONS(self):
        """Handle CORS preflight."""
        self.send_response(204)
        send_cors_headers(self)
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

        # Cluster agents poll config with the cluster key; everything else needs the user key
        cluster_ok = path == "/api/v1/config" and check_cluster_auth(self.headers)
        if not cluster_ok and not check_user_auth(self.headers):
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
        elif path == "/api/v1/approvals":
            self._respond(200, {"approvals": approvals.list_pending()})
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
        cfg = self.config_store.effective()
        if self._int_param(params, "version", 0) >= cfg["version"]:
            cfg = {"version": cfg["version"]}
        self._respond(200, cfg)

    def _handle_health(self):
        clusters = self.aggregator.get_cluster_health()
        total = len(clusters)
        healthy = sum(1 for c in clusters.values() if c["status"] == "healthy")
        severities = [i.severity for i in self._open_incidents()]
        critical = severities.count("critical")
        self._respond(200, {
            "region_status": "critical" if critical else "degraded" if severities or healthy < total else "healthy",
            "clusters_total": total,
            "clusters_healthy": healthy,
            "clusters": clusters,
            "active_incidents": len(severities),
            "critical_incidents": critical,
            "ai_enabled": self.chat_agent is not None,
        })

    def _open_incidents(self) -> list:
        return [i for i in list(self.incidents) if not i.closed_by]

    def _handle_close_incident(self, incident_id: str):
        """POST /api/v1/incidents/{id}/close. An ongoing problem opens a new incident."""
        incident = next((i for i in self._open_incidents() if i.incident_id == incident_id), None)
        if incident is None:
            self._respond(404, {"error": "This incident is no longer open."})
            return
        user = auth.get_username(self.headers)
        incident.closed_by = user
        log_action(AuditEntry(action="close_incident", target=incident.primary.summary, initiated_by=f"user:{user}",
                              result="success", incident_id=incident_id))
        self._respond(200, {"ok": True, "result": "Incident closed."})

    def _handle_clusters(self):
        self._respond(200, {"clusters": self.aggregator.get_cluster_health()})

    def _handle_incidents(self, params=None):
        user = (params or {}).get("user", [None])[0]
        incidents_data = [
            {"id": i.incident_id, "summary": i.primary.summary, "severity": i.severity,
             "timestamp": i.primary.timestamp, "last_seen": i.last_seen, "analysis": i.analysis,
             "events": [{"severity": e.severity, "summary": e.summary, "timestamp": e.timestamp,
                         "cluster": e.source.cluster, "node": e.source.node, "pod": e.source.pod}
                        for e in ([i.primary] + i.related)[:50]],
             "clusters": sorted({e.source.cluster for e in [i.primary] + i.related}),
             "related_count": len(i.related),
             "service": i.primary.source.service,
             "namespace": i.primary.source.pod.rpartition("/")[0],
             "probable_root": i.probable_root.summary if i.probable_root else ""}
            for i in self._open_incidents()[-50:]
        ]
        # Filter by team scope if user provided
        if user:
            from plugins.tenancy import filter_for_user
            incidents_data = filter_for_user(user, incidents_data,
                                             namespace_key="namespace", service_key="service")
        self._respond(200, {"incidents": incidents_data})

    def _handle_config_update(self, body: dict):
        """Accept config push from global plane."""
        try:
            version = self.config_store.update(body)
        except ValueError as e:
            self._respond(400, {"error": str(e)})
            return
        self._respond(200, {"ok": True, "version": version})

    def _handle_approval(self, path: str):
        """POST /api/v1/approvals/{id}/approve or /reject"""
        parts = path.split("/")  # ['', 'api', 'v1', 'approvals', id, verb]
        if len(parts) != 6 or parts[5] not in ("approve", "reject"):
            self._respond(404, {"error": "Not found"})
            return
        if not auth.USER_API_KEY:
            self._respond(403, {"error": "Set SMA_USER_API_KEY to use approvals over HTTP."})
            return
        out = approvals.resolve(parts[4], approve=parts[5] == "approve",
                                by=auth.get_username(self.headers))
        self._respond(200 if out["ok"] else 409, out)

    def _handle_chat(self, body: dict):
        query = body.get("query", "")
        if not query:
            self._respond(400, {"error": "Missing 'query' field"})
            return
        if not self.chat_agent:
            self._respond(503, {"error": "AI model not available. Set the model credentials; the region plane reconnects by itself."})
            return
        try:
            from plugins.secrets_scanner import redact
            with self.chat_lock:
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
        limit = max(1, min(self._int_param(params, "limit", 50), 1000))
        from plugins.audit import get_recent_actions
        self._respond(200, {"entries": get_recent_actions(limit=limit)})

    def _handle_readyz(self):
        # Ready means "can serve". Tying this to cluster health would take the region out of
        # rotation when a cluster fails, which then blocks the heartbeats that clear it.
        self._respond(200, {"ready": True, "clusters": len(self.aggregator.get_cluster_health())})

    def _serve_dashboard(self):
        html_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "index.html")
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

    @staticmethod
    def _parse(raw: bytes) -> dict:
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _int_param(params, name: str, default: int) -> int:
        try:
            return int((params or {}).get(name, [default])[0])
        except ValueError:
            return default

    def _respond(self, status: int, data: dict):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        send_cors_headers(self)
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def log_message(self, format, *args):
        logger.debug(format, *args)
