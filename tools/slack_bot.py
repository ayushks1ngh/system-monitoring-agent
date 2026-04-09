"""Slack bot server — handles interactive actions (approve/investigate/dismiss)."""

import os
import json
import logging
import threading
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs

from plugins.secrets_scanner import redact
from plugins.audit import log_action
from models import AuditEntry

logger = logging.getLogger("sma.slack")

# Pending remediations waiting for approval: {incident_id: {action, details, agent_callback}}
_pending_approvals: dict[str, dict] = {}


def register_pending_approval(incident_id: str, action: str, details: str, callback=None):
    """Register a remediation action waiting for Slack approval."""
    _pending_approvals[incident_id] = {
        "action": action,
        "details": details,
        "callback": callback,
    }


def resolve_approval(incident_id: str, approved_by: str) -> str:
    """Execute a pending remediation after approval."""
    pending = _pending_approvals.pop(incident_id, None)
    if not pending:
        return f"No pending approval for incident {incident_id}."

    log_action(AuditEntry(
        action=pending["action"],
        target=pending["details"],
        initiated_by="agent:remediation",
        result="approved",
        details=f"Approved by {approved_by} via Slack",
        incident_id=incident_id,
    ))

    if pending.get("callback"):
        try:
            result = pending["callback"]()
            return f"✅ Approved by @{approved_by}. {result}"
        except Exception as e:
            return f"Approved but execution failed: {e}"

    return f"✅ Approved by @{approved_by}. Action: {pending['action']}"


class SlackInteractionHandler(BaseHTTPRequestHandler):
    """HTTP handler for Slack interactive payloads (button clicks)."""

    agent = None  # Set externally before starting server

    def do_POST(self):
        content_length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(content_length).decode()

        # Slack sends interactive payloads as form-encoded with a "payload" key
        params = parse_qs(body)
        payload_str = params.get("payload", [None])[0]
        if not payload_str:
            self.send_response(400)
            self.end_headers()
            return

        try:
            payload = json.loads(payload_str)
        except json.JSONDecodeError:
            self.send_response(400)
            self.end_headers()
            return

        # Verify token (optional but recommended)
        # token = payload.get("token")

        action_id = payload.get("actions", [{}])[0].get("action_id", "")
        incident_id = payload.get("actions", [{}])[0].get("value", "")
        user = payload.get("user", {}).get("name", "unknown")
        channel = payload.get("channel", {}).get("id", "")
        thread_ts = payload.get("message", {}).get("ts", "")

        response_text = self._handle_action(action_id, incident_id, user, channel, thread_ts)

        # Respond to Slack
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"text": redact(response_text)}).encode())

    def _handle_action(self, action_id: str, incident_id: str, user: str,
                       channel: str, thread_ts: str) -> str:
        if action_id == "approve_remediation":
            return resolve_approval(incident_id, approved_by=user)

        elif action_id == "investigate_more":
            if self.agent:
                result = self.agent(f"Investigate incident {incident_id} in more detail.")
                return redact(str(result))
            return "Agent not available for investigation."

        elif action_id == "dismiss_alert":
            log_action(AuditEntry(
                action="dismiss_alert", target=incident_id,
                initiated_by=f"user:{user}", result="dismissed",
            ))
            return f"Alert dismissed by @{user}."

        return f"Unknown action: {action_id}"

    def log_message(self, format, *args):
        logger.debug(format, *args)


def start_slack_server(agent=None, port: int = 3000):
    """Start the Slack interaction server in a background thread."""
    SlackInteractionHandler.agent = agent
    server = ThreadingHTTPServer(("0.0.0.0", port), SlackInteractionHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info(f"Slack interaction server listening on port {port}")
    return server
