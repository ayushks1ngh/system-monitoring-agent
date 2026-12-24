"""Alerts for new incidents. Works without an LLM.

Slack is used when SLACK_WEBHOOK_URL is set, or SLACK_BOT_TOKEN with notifications.slack.enabled.
The generic webhook uses SMA_WEBHOOK_URL or notifications.webhook.url.
"""

import logging
import os

from config_loader import load_yaml
from plugins.secrets_scanner import redact

logger = logging.getLogger("sma.alerts")


def webhook_url() -> str:
    cfg = load_yaml("notifications.yaml").get("notifications", {}).get("webhook", {})
    return os.environ.get("SMA_WEBHOOK_URL") or (cfg.get("url", "") if cfg.get("enabled") else "")


def send_incident_alert(incident_id: str, severity: str, summary: str, detail: str):
    from tools.notifications import (_send_slack_bot, _send_slack_webhook, _send_webhook, build_alert_blocks)

    summary, detail = redact(summary), redact(detail)
    text = f"[{severity.upper()}] {summary}\n{detail}"
    slack = load_yaml("notifications.yaml").get("notifications", {}).get("slack", {})
    results = []
    if slack.get("enabled") and os.environ.get("SLACK_BOT_TOKEN"):
        blocks = build_alert_blocks(severity, summary[:140], detail[:2900], incident_id, [
            {"label": "Investigate", "action_id": "investigate_more"},
            {"label": "Dismiss", "action_id": "dismiss_alert"}])
        out = _send_slack_bot(slack.get("channels", {}).get(severity, ""), text, severity, blocks=blocks)
        results.append(out.get("error", "sent"))
    elif os.environ.get("SLACK_WEBHOOK_URL"):
        results.append(_send_slack_webhook(text, severity))
    if webhook_url():
        results.append(_send_webhook(webhook_url(), text, severity))
    for r in results:
        if "fail" in r.lower() or "error" in r.lower() or "_" in r:
            logger.warning(f"Alert for {incident_id}: {r}")
