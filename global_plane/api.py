"""Global Plane API — serves dashboard, cross-region health, config management."""

import json
import os
import logging
import socketserver
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from plugins.auth import check_user_auth

logger = logging.getLogger("sma.global.api")


class ReusableThreadingHTTPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


class GlobalAPIHandler(BaseHTTPRequestHandler):
    """HTTP API for the global plane."""

    get_health_fn = None
    get_incidents_fn = None
    get_regions_fn = None
    get_config_fn = None
    update_config_fn = None
    chat_fn = None

    def do_GET(self):
        path = urlparse(self.path).path

        # Unauthenticated endpoints
        if path == "/" or path == "/dashboard":
            self._serve_dashboard()
            return
        if path == "/healthz":
            self._json_response(200, {"status": "ok"})
            return

        # Authenticated endpoints
        if not check_user_auth(self.headers):
            self._json_response(401, {"error": "Unauthorized"})
            return

        if path == "/api/v1/health":
            self._json_response(200, self.get_health_fn())
        elif path == "/api/v1/regions":
            self._json_response(200, self.get_regions_fn())
        elif path == "/api/v1/incidents":
            self._json_response(200, self.get_incidents_fn())
        elif path == "/api/v1/config":
            self._json_response(200, self.get_config_fn())
        else:
            self._json_response(404, {"error": "Not found"})

    def do_POST(self):
        path = urlparse(self.path).path

        if not check_user_auth(self.headers):
            self._json_response(401, {"error": "Unauthorized"})
            return

        body = self._read_body()

        if path == "/api/v1/config":
            result = self.update_config_fn(body)
            self._json_response(200, result)
        elif path == "/api/v1/chat":
            query = body.get("query", "")
            if not query:
                self._json_response(400, {"error": "Missing 'query' field"})
                return
            response = self.chat_fn(query)
            self._json_response(200, {"response": response})
        else:
            self._json_response(404, {"error": "Not found"})

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
        self.end_headers()

    def _read_body(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode())
        except json.JSONDecodeError:
            return {}

    def _json_response(self, status: int, data: dict):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key, Authorization")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def _serve_dashboard(self):
        import os
        html_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard", "index.html")
        if not os.path.exists(html_path):
            self._json_response(404, {"error": "Dashboard not found"})
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        with open(html_path, "rb") as f:
            self.wfile.write(f.read())

    def log_message(self, format, *args):
        logger.debug(format, *args)
