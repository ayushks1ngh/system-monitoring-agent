"""Notification dispatcher — Slack, webhooks, and future channels."""

import os
import json
import logging
import requests
from strands import tool

logger = logging.getLogger("sma.notify")


def _send_slack_webhook(message: str, severity: str = "info", blocks: list = None) -> str:
    """Send via Slack incoming webhook (simple, no bot token needed)."""
    url = os.environ.get("SLACK_WEBHOOK_URL")
    if not url:
        return "SLACK_WEBHOOK_URL not configured."

    color = {"critical": "#FF0000", "warning": "#FFA500", "info": "#36A64F"}.get(severity, "#36A64F")

    payload = {
        "attachments": [{
            "color": color,
            "text": message,
            "fallback": message,
        }]
    }
    if blocks:
        payload["blocks"] = blocks

    try:
        resp = requests.post(url, json=payload, timeout=10)
        resp.raise_for_status()
        return "Slack notification sent."
    except requests.RequestException as e:
        logger.error(f"Slack webhook failed: {e}")
        return f"Slack notification failed: {e}"


def _send_slack_bot(channel: str, message: str, severity: str = "info",
                    blocks: list = None, thread_ts: str = None) -> dict:
    """Send via Slack Bot API (richer: buttons, threads, interactive)."""
    token = os.environ.get("SLACK_BOT_TOKEN")
    if not token:
        return {"error": "SLACK_BOT_TOKEN not configured."}

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    payload = {"channel": channel, "text": message}
    if blocks:
        payload["blocks"] = blocks
    if thread_ts:
        payload["thread_ts"] = thread_ts

    try:
        resp = requests.post("https://slack.com/api/chat.postMessage",
                             headers=headers, json=payload, timeout=10)
        data = resp.json()
        if not data.get("ok"):
            return {"error": data.get("error", "Unknown Slack API error")}
        return {"ok": True, "ts": data.get("ts"), "channel": data.get("channel")}
    except requests.RequestException as e:
        return {"error": str(e)}


def _send_webhook(url: str, message: str, severity: str = "info") -> str:
    """Send to a generic webhook endpoint."""
    try:
        resp = requests.post(url, json={"message": message, "severity": severity}, timeout=10)
        resp.raise_for_status()
        return "Webhook sent."
    except requests.RequestException as e:
        return f"Webhook failed: {e}"


def build_alert_blocks(severity: str, summary: str, analysis: str,
                       incident_id: str = "", actions: list = None) -> list:
    """Build Slack Block Kit message for an alert with action buttons."""
    icon = {"critical": "🔴", "warning": "⚠️", "info": "ℹ️"}.get(severity, "ℹ️")

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"{icon} {severity.upper()}: {summary}"}
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": analysis}
        },
    ]

    if actions and incident_id:
        elements = []
        for action in actions:
            elements.append({
                "type": "button",
                "text": {"type": "plain_text", "text": action["label"]},
                "action_id": action["action_id"],
                "value": incident_id,
                "style": action.get("style"),  # "primary" or "danger"
            })
        blocks.append({"type": "actions", "elements": elements})

    return blocks


@tool
def notify_slack(message: str, severity: str = "info", channel: str = "") -> str:
    """Send a notification to Slack. Uses webhook if no channel specified, bot API if channel given.
    severity: 'critical', 'warning', or 'info'."""
    if channel:
        result = _send_slack_bot(channel, message, severity)
        return result.get("error") or "Sent to Slack."
    return _send_slack_webhook(message, severity)


@tool
def send_alert_to_slack(severity: str, summary: str, analysis: str,
                        incident_id: str = "", channel: str = "") -> str:
    """Send a rich alert to Slack with pre-analysis and action buttons.
    Includes Approve, Investigate More, and Dismiss buttons."""
    actions = [
        {"label": "✅ Approve Fix", "action_id": "approve_remediation", "style": "primary"},
        {"label": "🔍 Investigate More", "action_id": "investigate_more"},
        {"label": "Dismiss", "action_id": "dismiss_alert"},
    ]
    blocks = build_alert_blocks(severity, summary, analysis, incident_id, actions)

    if channel:
        result = _send_slack_bot(channel, summary, severity, blocks=blocks)
        return result.get("error") or "Alert sent to Slack."
    return _send_slack_webhook(f"[{severity.upper()}] {summary}\n{analysis}", severity)


@tool
def send_webhook(url: str, message: str, severity: str = "info") -> str:
    """Send a notification to a generic webhook URL."""
    return _send_webhook(url, message, severity)
