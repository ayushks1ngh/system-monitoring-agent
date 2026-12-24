"""Slack bot server — handles interactive actions (approve/investigate/dismiss)."""

import os
import hashlib
import hmac
import json
import logging
import threading
import time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import parse_qs

import requests

from plugins.secrets_scanner import redact
from plugins.approvals import resolve
from plugins.audit import log_action
from plugins.auth import read_raw_body
from models import AuditEntry

logger = logging.getLogger("sma.slack")


def verify_signature(secret: str, timestamp: str, body: bytes, signature: str) -> bool:
    """Check Slack's v0 request signature; rejects requests older than five minutes."""
    try:
        if not secret or abs(time.time() - int(timestamp)) > 300:
            return False
    except ValueError:
        return False
    digest = hmac.new(secret.encode(), b"v0:" + timestamp.encode() + b":" + body, hashlib.sha256)
    return hmac.compare_digest(("v0=" + digest.hexdigest()).encode(), signature.encode())


def _reply_later(response_url: str, work):
    """Run slow work off the request thread and post the result back to Slack."""
    def run():
        try:
            text = str(work())
        except Exception as e:
            logger.error(f"Slack action failed: {e}")
            text = "Investigation failed. See the agent log."
        # Only ever post to Slack, even though the signature has been checked
        if response_url.startswith("https://hooks.slack.com/"):
            try:
                requests.post(response_url, json={"text": redact(text), "replace_original": False}, timeout=10)
            except requests.RequestException as e:
                logger.error(f"Slack reply failed: {e}")
    threading.Thread(target=run, daemon=True).start()


def handle_interaction(headers, raw: bytes, investigate=None) -> tuple[int, dict]:
    """Handle a signed Slack button click. `investigate` takes an incident id and returns text."""
    if not verify_signature(os.environ.get("SLACK_SIGNING_SECRET", ""),
                            headers.get("X-Slack-Request-Timestamp", ""), raw,
                            headers.get("X-Slack-Signature", "")):
        return 401, {"error": "Invalid Slack signature"}
    try:
        payload = json.loads(parse_qs(raw.decode())["payload"][0])
        action = payload["actions"][0]
        action_id, value = action["action_id"], action.get("value", "")
    except (KeyError, IndexError, TypeError, ValueError):
        return 400, {"error": "Malformed payload"}
    user = payload.get("user", {}).get("name", "unknown")

    if action_id == "approve_remediation":
        out = resolve(value, approve=True, by=f"slack:{user}")
        text = out.get("result") or out.get("error", "")
    elif action_id == "investigate_more":
        if investigate is None:
            text = "Investigation needs a model, and none is configured."
        else:
            _reply_later(payload.get("response_url", ""), lambda: investigate(value))
            text = "Investigating..."
    elif action_id == "dismiss_alert":
        log_action(AuditEntry(action="dismiss_alert", target=value,
                              initiated_by=f"user:slack:{user}", result="dismissed"))
        text = f"Alert dismissed by @{user}."
    else:
        text = f"Unknown action: {action_id}"
    return 200, {"text": redact(text)}


class SlackInteractionHandler(BaseHTTPRequestHandler):
    """Standalone endpoint for CLI chat mode. The region plane serves POST /slack/actions itself."""

    agent = None  # Set externally before starting server

    def do_POST(self):
        raw = read_raw_body(self) or b""  # an empty body fails the signature check
        agent = self.agent
        investigate = (lambda i: agent(f"Investigate incident {i} in more detail.")) if agent else None
        status, body = handle_interaction(self.headers, raw, investigate)
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

    def log_message(self, format, *args):
        logger.debug(format, *args)


def start_slack_server(agent=None, port: int = 3000):
    """Start the Slack interaction server in a background thread."""
    if not os.environ.get("SLACK_SIGNING_SECRET"):
        logger.error("Slack interaction server not started: SLACK_SIGNING_SECRET is not set")
        return None
    SlackInteractionHandler.agent = agent
    server = ThreadingHTTPServer(("0.0.0.0", port), SlackInteractionHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    logger.info(f"Slack interaction server listening on port {port}")
    return server
