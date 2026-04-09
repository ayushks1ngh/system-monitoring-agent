# Design Doc: User Interface

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** UI-1 through UI-5  
**Phase:** 1 (CLI), 2 (Slack), 4 (Web dashboard, PagerDuty)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

Chat-first, not dashboard-first. The primary interface is conversational — users investigate and remediate through natural language. Dashboards and integrations layer on top for visibility and notifications.

---

## 2. Interface Hierarchy

```
Phase 1:  CLI (interactive + one-shot commands)
Phase 2:  Slack (alerts + approve/reject + conversational)
Phase 4:  Web Dashboard (health map + incident feed + chat)
Phase 4:  PagerDuty (enriched alerts)
```

---

## 3. CLI Interface (UI-1) — Phase 1

### 3.1 Interactive Chat Mode

```python
import asyncio
from strands import Agent
from strands.agent.conversation_manager import SlidingWindowConversationManager

def cli_chat(agent: Agent):
    """Interactive conversational CLI."""
    print("System Monitoring Agent — type 'exit' to quit")
    print("-" * 50)

    while True:
        try:
            user_input = input("\n> ").strip()
            if user_input.lower() in ("exit", "quit", "/quit"):
                break
            if not user_input:
                continue

            response = agent(user_input)
            print(f"\n{response}")

        except KeyboardInterrupt:
            break
```

### 3.2 One-Shot Commands

```
$ sma health
┌─────────────────────────────────────────┐
│ Cluster: prod-cluster-1                 │
│ Status:  ⚠️  WARNING                    │
│                                         │
│ Nodes:     3/3 healthy                  │
│ Pods:      42/45 running (3 warning)    │
│ CPU:       62% avg (payment-svc: 89%)   │
│ Memory:    71% avg                      │
│ Disk:      54% avg                      │
│                                         │
│ Active Alerts:                          │
│  ⚠️  payment-service CPU 89% (>80%)     │
│  ⚠️  worker-pool 2 pod restarts         │
│  ℹ️  disk trending: 78% in 48h          │
└─────────────────────────────────────────┘

$ sma incidents
┌──────┬──────────┬──────────┬────────────────────────────┬──────────┐
│ ID   │ Severity │ Status   │ Summary                    │ Age      │
├──────┼──────────┼──────────┼────────────────────────────┼──────────┤
│ 1042 │ WARNING  │ OPEN     │ payment-service high CPU   │ 18m      │
│ 1041 │ INFO     │ RESOLVED │ worker-pool pod restart    │ 2h       │
│ 1040 │ CRITICAL │ RESOLVED │ postgres connection pool   │ 1d       │
└──────┴──────────┴──────────┴────────────────────────────┴──────────┘

$ sma investigate 1042
[Agent runs diagnostics, outputs RCA report]

$ sma chat
[Enters interactive mode]
```

### 3.3 CLI Implementation

```python
import argparse

def main():
    parser = argparse.ArgumentParser(prog="sma", description="System Monitoring Agent")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("chat", help="Interactive conversational mode")
    sub.add_parser("health", help="Quick health summary")
    sub.add_parser("incidents", help="List recent incidents")

    inv = sub.add_parser("investigate", help="Investigate a specific incident")
    inv.add_argument("incident_id", type=str)

    cfg = sub.add_parser("config", help="View/update configuration")
    cfg.add_argument("action", choices=["show", "set"])
    cfg.add_argument("key", nargs="?")
    cfg.add_argument("value", nargs="?")

    args = parser.parse_args()

    agent = build_agent()

    if args.command == "chat":
        cli_chat(agent)
    elif args.command == "health":
        print(agent("Give me a brief health summary of the cluster."))
    elif args.command == "incidents":
        print(agent("List recent incidents in a table format."))
    elif args.command == "investigate":
        print(agent(f"Investigate incident {args.incident_id} in detail."))
    elif args.command == "config":
        handle_config(args)
    else:
        parser.print_help()
```

---

## 4. Slack Integration (UI-2) — Phase 2

### 4.1 Alert Flow

```
Incident detected
       │
       ▼
Agent generates pre-analysis
       │
       ▼
Post to Slack channel:
┌──────────────────────────────────────────┐
│ 🔴 CRITICAL: postgres connection pool    │
│    exhausted in prod-cluster-1           │
│                                          │
│ Pre-analysis:                            │
│ • Connection pool at 100/100             │
│ • payment-service v2.4.1 deployed 18m   │
│   ago introduced N+1 query              │
│ • DB query count 3x baseline            │
│                                          │
│ Recommended: Rollback payment-service    │
│                                          │
│ [Approve Rollback] [Investigate More]    │
│ [Dismiss]                                │
└──────────────────────────────────────────┘
```

### 4.2 Approval via Slack

```python
from slack_bolt import App

slack_app = App(token=os.environ["SLACK_BOT_TOKEN"])

@slack_app.action("approve_remediation")
def handle_approve(ack, body, say):
    ack()
    incident_id = body["actions"][0]["value"]
    user = body["user"]["name"]

    # Resume the interrupted agent
    result = resume_remediation(incident_id, approved_by=user)

    say(f"✅ Remediation approved by @{user}. {result}")

@slack_app.action("investigate_more")
def handle_investigate(ack, body, say):
    ack()
    incident_id = body["actions"][0]["value"]

    # Run deeper investigation
    result = agent(f"Investigate incident {incident_id} in more detail.")
    say(thread_ts=body["message"]["ts"], text=str(result))
```

### 4.3 Conversational in Threads

Users can reply in the Slack thread to ask follow-up questions:

```
User (in thread): "What changed in that deployment?"
Agent: "Commit abc123 by @alice: 'Add order history to checkout'..."

User (in thread): "Approve the rollback"
Agent: "⚠️ Rolling back payment-service to v2.4.0... Done. Latency recovering."
```

---

## 5. Web Dashboard (UI-3) — Phase 4

### 5.1 Pages

| Page | Content |
|---|---|
| Global Health | Region cards (green/yellow/red), cluster count, active incidents |
| Region Detail | Cluster list, regional incidents, agent activity |
| Incident Feed | Timeline of all incidents, filterable by region/severity/status |
| Incident Detail | Timeline, RCA, remediation history, audit log |
| Chat | Conversational interface (same agent, web UI) |
| Capacity | Forecast charts per region, alerts for upcoming breaches |
| Config | View/edit thresholds, approved actions, service graph |
| Audit Log | Searchable log of all agent actions |

### 5.2 Tech Stack

- Frontend: React + TypeScript
- Real-time: WebSocket connection to global plane
- API: REST endpoints defined in ARD section 12
- Auth: OIDC/SSO integration

### 5.3 Real-Time Updates

```typescript
// WebSocket client for live incident feed
const ws = new WebSocket(`wss://${API_HOST}/api/v1/ws/events`);

ws.onmessage = (msg) => {
  const event = JSON.parse(msg.data);
  switch (event.type) {
    case "incident_created":
      addToFeed(event);
      break;
    case "incident_updated":
      updateInFeed(event);
      break;
    case "incident_resolved":
      markResolved(event);
      break;
    case "health_update":
      updateRegionCard(event);
      break;
  }
};
```

---

## 6. PagerDuty Integration (UI-4) — Phase 4

```python
@tool
def create_pagerduty_incident(title: str, severity: str, details: str,
                               service_key: str) -> str:
    """Create a PagerDuty incident enriched with agent analysis."""
    payload = {
        "routing_key": service_key,
        "event_action": "trigger",
        "payload": {
            "summary": title,
            "severity": severity,  # critical, error, warning, info
            "source": "system-monitoring-agent",
            "custom_details": {
                "agent_analysis": details,
                "dashboard_link": f"https://sma.internal/incidents/{incident_id}"
            }
        }
    }
    resp = requests.post("https://events.pagerduty.com/v2/enqueue", json=payload)
    return f"PagerDuty incident created: {resp.json().get('dedup_key')}"
```

---

## 7. Progressive Disclosure Pattern (UI-5)

All interfaces follow the same pattern:

```
Level 1 — Summary (default)
  "3 regions healthy. us-east-1 has 2 warnings."

Level 2 — Drill down (on request)
  "payment-service: CPU 89%, caused by deploy v2.4.1 18m ago."

Level 3 — Deep dive (on request)
  "Commit abc123 changed checkout.py. N+1 query on orders table.
   DB query count: 1200/min → 3600/min. Timeline: [deploy 14:02,
   spike 14:05, alert 14:07]."

Level 4 — Action (on request)
  "Rollback to v2.4.0? [approve/deny]"
```

This works identically in CLI, Slack, and web — the agent's conversational style handles it naturally.

---

## 8. Notification Dispatcher

Unified notification tool used by all agents:

```python
@tool
def notify(channel: str, message: str, severity: str = "info",
           incident_id: str = "") -> str:
    """Send notification to configured channels.
    channel: 'slack' | 'pagerduty' | 'email' | 'webhook'"""

    dispatchers = {
        "slack": send_slack_message,
        "pagerduty": create_pagerduty_incident,
        "email": send_email,
        "webhook": send_webhook,
    }

    dispatcher = dispatchers.get(channel)
    if not dispatcher:
        return f"Unknown channel: {channel}"

    return dispatcher(message=message, severity=severity, incident_id=incident_id)
```

**Notification routing config:**

```yaml
# config/notifications.yaml
notifications:
  critical:
    channels: [slack, pagerduty]
    slack_channel: "#incidents-critical"
  warning:
    channels: [slack]
    slack_channel: "#incidents-warning"
  info:
    channels: [slack]
    slack_channel: "#incidents-info"
  resolved:
    channels: [slack]
    slack_channel: "#incidents-resolved"
```
