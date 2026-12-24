# System Monitoring Agent — Architecture Document

**Created:** Thursday, 2026-04-09 08:05 CDT  
**Framework:** [Strands Agents SDK](https://strandsagents.com/) (AWS)  
**Status:** Design Phase

---

## Vision

A proactive, self-healing, distributed system monitoring agent built on Strands Agents. Unlike existing tools that are reactive (alert → investigate), this agent predicts, prevents, correlates, and remediates — conversationally.

---

## Three-Tier Distributed Topology

```
┌──────────────────────────────────────────────────────────────┐
│                        GLOBAL PLANE                          │
│                   (Single control point)                     │
│                                                              │
│  ┌───────────┐ ┌────────────┐ ┌────────────┐ ┌───────────┐ │
│  │  Global   │ │  Incident  │ │ Cross-Reg  │ │  Global   │ │
│  │ Dashboard │ │ Correlator │ │Orchestrator│ │  Config   │ │
│  └───────────┘ └────────────┘ └────────────┘ └───────────┘ │
│                        │                                     │
│              ┌─────────┴──────────┐                          │
│              │  Event Bus (NATS   │                          │
│              │  JetStream/Kafka)  │                          │
│              └─────────┬──────────┘                          │
└────────────────────────┼─────────────────────────────────────┘
                         │
          ┌──────────────┼──────────────┐
          │              │              │
┌─────────▼───┐  ┌──────▼──────┐  ┌───▼──────────┐
│ REGION PLANE│  │ REGION PLANE│  │ REGION PLANE  │
│  us-east-1  │  │  eu-west-1  │  │  ap-south-1   │
│             │  │             │  │               │
│ ┌─────────┐ │  │ ┌─────────┐ │  │ ┌─────────┐   │
│ │ Triage  │ │  │ │ Triage  │ │  │ │ Triage  │   │
│ │ Agent   │ │  │ │ Agent   │ │  │ │ Agent   │   │
│ └─────────┘ │  │ └─────────┘ │  │ └─────────┘   │
│ ┌─────────┐ │  │ ┌─────────┐ │  │ ┌─────────┐   │
│ │Diagnose │ │  │ │Diagnose │ │  │ │Diagnose │   │
│ │ Agent   │ │  │ │ Agent   │ │  │ │ Agent   │   │
│ └─────────┘ │  │ └─────────┘ │  │ └─────────┘   │
│ ┌─────────┐ │  │ ┌─────────┐ │  │ ┌─────────┐   │
│ │Remediate│ │  │ │Remediate│ │  │ │Remediate│   │
│ │ Agent   │ │  │ │ Agent   │ │  │ │ Agent   │   │
│ └─────────┘ │  │ └─────────┘ │  │ └─────────┘   │
│      │      │  │      │      │  │      │        │
│ ┌────▼────┐ │  │ ┌────▼────┐ │  │ ┌────▼────┐   │
│ │Cluster  │ │  │ │Cluster  │ │  │ │Cluster  │   │
│ │Agents   │ │  │ │Agents   │ │  │ │Agents   │   │
│ └─────────┘ │  │ └─────────┘ │  │ └─────────┘   │
└─────────────┘  └─────────────┘  └───────────────┘
```

---

## Tier Responsibilities

### Cluster Agent (Edge — per cluster)

- Lightweight collector (DaemonSet / sidecar)
- Local metric collection: CPU, memory, disk, network, pod status
- Local anomaly detection (no round-trip to region)
- Executes pre-approved remediations autonomously
- Streams events up to Region Plane via gRPC
- Offline-capable: queues events locally if region is unreachable

### Region Plane (per region)

- Aggregates data from all clusters in the region
- Runs full multi-agent system (triage, diagnostics, remediation, capacity)
- Cross-cluster incident correlation within the region
- Holds regional config, thresholds, runbooks
- Streams summarized events + unresolved incidents to Global Plane
- Operates independently if Global Plane is down (regional autonomy)

### Global Plane (single instance)

- Cross-region incident correlation
- Global dashboard + conversational interface
- Config/policy/runbook push-down to all regions
- Fleet-wide capacity planning
- Postmortem generation with cross-region timeline
- Processes only aggregated events — never raw metrics

---

## Design Principles

1. **Data stays local, intelligence flows up.** Raw metrics never leave the cluster. Only events, anomalies, and summaries propagate upward.
2. **Each tier is self-sufficient.** Global down → regions keep working. Region down → clusters keep monitoring and remediating.
3. **Config flows down, events flow up.** Global pushes policies → regions → clusters. Incidents bubble up clusters → regions → global.

---

## Communication Layer

| Path | Protocol | Why |
|---|---|---|
| Cluster ↔ Region | gRPC bidirectional stream | Low latency, typed, same network |
| Region ↔ Global | NATS JetStream / Kafka | Durable, handles WAN partitions |
| User ↔ Global | REST API + WebSocket | Dashboard + chat |
| User ↔ Region | Direct (optional) | For regional ops teams |

---

## Multi-Agent System (Strands Native)

Each region runs these specialist agents using Strands' agent-as-tool pattern:

| Agent | Role |
|---|---|
| **Triage** | Receives alerts, classifies severity, deduplicates, routes to specialist |
| **Diagnostics** | Deep-dives into logs, metrics, traces to find root cause |
| **Remediation** | Executes pre-approved fixes (restart, scale, rollback) with approval gates |
| **Capacity Planning** | Analyzes trends, predicts resource needs |
| **Postmortem** | Auto-generates incident reports after resolution |

---

## Strands Features Used

- `@tool` — all monitoring/remediation functions
- `Agent(tools=[other_agent])` — multi-agent composition
- `SteeringHandler` — safety guardrails (block destructive commands, redact secrets, rate-limit actions)
- `AgentSkills` — runbooks loaded on demand
- `SlidingWindowConversationManager` — multi-turn investigations
- `interrupt()` — human approval for dangerous operations
- OpenTelemetry — agent self-observability
- `strands_evals` — test agent accuracy

---

## Monitoring Tools (`@tool` functions)

### Infrastructure
- AWS CloudWatch metrics, ECS/EKS status, RDS health, Lambda errors
- Kubernetes: pod status, events, resource usage, HPA state
- Docker: container health, resource limits, restart counts

### Observability
- Prometheus/Grafana: PromQL queries, dashboard data
- Logs: CloudWatch Logs, ELK, Loki — structured search
- APM: X-Ray traces, Datadog/New Relic spans

### CI/CD
- GitHub Actions, Jenkins, CodePipeline status
- Deployment history, config change tracking

### Notifications
- Slack, PagerDuty, Teams, email, webhooks

---

## Safety & Guardrails

- Block destructive commands (`kubectl delete`, `DROP TABLE`, etc.)
- Human approval required for production changes
- Secrets redaction on all outputs
- Rate-limited remediation (no restart loops)
- Full audit log of every agent action
- RBAC: who can approve what
- Multi-tenancy: teams see only their services

---

## End-User Experience

### Personas

| Persona | Interface | Experience |
|---|---|---|
| Platform Engineer | Chat (CLI/Slack/Web) | Conversational investigation + remediation |
| Engineering Manager | Web Dashboard | Global health map, incident trends, cost savings |
| On-Call Engineer | Slack/PagerDuty | Alert with pre-analysis + one-click approve |
| SRE Lead | Chat + Dashboard | Capacity forecasts, cross-region trends |

### UX Principles

- **No context switching** — everything from chat, no jumping between Grafana/kubectl/CloudWatch
- **Progressive disclosure** — summary → drill down → take action
- **Natural approval gates** — conversational confirmation, not modal popups
- **Works where you are** — Slack, Teams, CLI, web, PagerDuty

---

## Build Roadmap

### Phase 1: Single Cluster MVP (Week 1)
- Project scaffolding with Strands
- Core monitoring tools (system metrics, k8s/docker status, log search)
- Triage + Diagnostics agents
- CLI conversational interface
- Basic safety steering plugin

### Phase 2: Remediation + Runbooks (Week 2-3)
- Remediation agent with approval gates
- Runbooks as Strands Skills
- Slack/webhook notifications
- Secrets scanner, audit logging

### Phase 3: Multi-Cluster (Week 3-4)
- Cluster agent (lightweight edge collector)
- Region plane aggregation
- gRPC cluster ↔ region communication
- Cross-cluster incident correlation
- Basic web dashboard

### Phase 4: Multi-Region + Global Plane (Week 5-6)
- Global plane with NATS/Kafka event bus
- Cross-region correlation
- Global config push-down
- Capacity planning + postmortem agents

### Phase 5: Production Hardening (Week 7-8)
- Auth & RBAC
- Multi-tenancy
- OpenTelemetry for agent observability
- Strands Evals test suite
- Helm chart for deployment
- Documentation

---

## Project Structure

```
system_monitoring_agent/
├── main.py                      # Entry point, agent orchestration
├── agents/
│   ├── triage.py                # Alert triage & routing
│   ├── diagnostics.py           # Root cause analysis
│   ├── remediation.py           # Auto-healing actions
│   ├── capacity.py              # Capacity planning & prediction
│   └── postmortem.py            # Incident report generation
├── tools/
│   ├── aws.py                   # CloudWatch, ECS, RDS tools
│   ├── kubernetes.py            # kubectl wrapper tools
│   ├── docker.py                # Docker health tools
│   ├── metrics.py               # Prometheus/Grafana queries
│   ├── logs.py                  # Log search & analysis
│   ├── git.py                   # Recent deploys, config changes
│   └── notifications.py         # Slack, PagerDuty, email
├── plugins/
│   ├── safety.py                # SteeringHandler for guardrails
│   ├── audit.py                 # Action audit logging
│   └── secrets_scanner.py       # Redact secrets from output
├── skills/
│   ├── runbook_k8s_pod_crash/   # Runbook: pod crash loops
│   ├── runbook_high_cpu/        # Runbook: CPU spikes
│   └── runbook_disk_full/       # Runbook: disk pressure
├── config/
│   ├── thresholds.yaml          # Alert thresholds
│   ├── services.yaml            # Service dependency graph
│   └── approved_actions.yaml    # Pre-approved remediation actions
├── requirements.txt
└── README.md
```

---

## Differentiators vs Existing Tools

| Existing tools | This agent |
|---|---|
| Reactive (alert → investigate) | Proactive (predict + prevent) |
| Static runbooks | AI-reasoned runbook execution |
| Siloed (logs OR metrics OR traces) | Correlated across all signals |
| Dashboard-first | Conversation-first |
| Manual remediation | Auto-healing with approval gates |
| Single-purpose | Multi-agent specialist system |
| No learning | Learns from past incidents |
| Single cluster | Distributed: cluster → region → global |
| Centralized processing | Edge intelligence, local autonomy |
