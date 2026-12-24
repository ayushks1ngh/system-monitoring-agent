"""PagerDuty integration — create and resolve incidents."""

import os
import requests
from strands import tool

PD_ROUTING_KEY = os.environ.get("PAGERDUTY_ROUTING_KEY", "")


@tool
def create_pagerduty_incident(title: str, severity: str, details: str) -> str:
    """Create a PagerDuty incident enriched with agent analysis.
    severity: 'critical', 'error', 'warning', 'info'."""
    if not PD_ROUTING_KEY:
        return "PAGERDUTY_ROUTING_KEY not configured."
    try:
        resp = requests.post("https://events.pagerduty.com/v2/enqueue", json={
            "routing_key": PD_ROUTING_KEY,
            "event_action": "trigger",
            "payload": {
                "summary": title,
                "severity": severity,
                "source": "system-monitoring-agent",
                "custom_details": {"agent_analysis": details},
            },
        }, timeout=10)
        resp.raise_for_status()
        return f"PagerDuty incident created: {resp.json().get('dedup_key', 'ok')}"
    except requests.RequestException as e:
        return f"PagerDuty failed: {e}"


@tool
def resolve_pagerduty_incident(dedup_key: str) -> str:
    """Resolve a PagerDuty incident by its dedup key."""
    if not PD_ROUTING_KEY:
        return "PAGERDUTY_ROUTING_KEY not configured."
    try:
        resp = requests.post("https://events.pagerduty.com/v2/enqueue", json={
            "routing_key": PD_ROUTING_KEY,
            "event_action": "resolve",
            "dedup_key": dedup_key,
        }, timeout=10)
        resp.raise_for_status()
        return f"PagerDuty incident resolved: {dedup_key}"
    except requests.RequestException as e:
        return f"PagerDuty resolve failed: {e}"
