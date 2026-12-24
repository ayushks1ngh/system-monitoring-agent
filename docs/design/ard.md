# Architecture Requirements Document — System Monitoring Agent

**Created:** Thursday, 2026-04-09 08:10 CDT  
**Version:** 1.0  
**Status:** Draft  
**References:** [architecture.md](./architecture.md) | [prd.md](./prd.md)

---

## 1. System Context

```
                    ┌──────────────┐
                    │   End Users  │
                    │ CLI/Slack/Web│
                    └──────┬───────┘
                           │ REST / WebSocket / Slack API
                    ┌──────▼───────┐
                    │ Global Plane │
                    └──────┬───────┘
                           │ NATS JetStream
              ┌────────────┼────────────┐
              │            │            │
       ┌──────▼──┐  ┌─────▼───┐  ┌────▼─────┐
       │ Region  │  │ Region  │  │ Region   │
       │ Plane   │  │ Plane   │  │ Plane    │
       └────┬────┘  └────┬────┘  └────┬─────┘
            │ gRPC        │ gRPC       │ gRPC
       ┌────▼────┐  ┌────▼────┐  ┌────▼─────┐
       │Cluster  │  │Cluster  │  │Cluster   │
       │Agents   │  │Agents   │  │Agents    │
       └────┬────┘  └────┬────┘  └────┬─────┘
            │             │            │
       ┌────▼────┐  ┌────▼────┐  ┌────▼─────┐
       │ Infra   │  │ Infra   │  │ Infra    │
       │ (K8s,   │  │ (K8s,   │  │ (K8s,    │
       │  AWS,   │  │  AWS,   │  │  AWS,    │
       │  Docker)│  │  Docker)│  │  Docker) │
       └─────────┘  └─────────┘  └──────────┘
```

---

## 2. Component Architecture

### 2.1 Cluster Agent

**Deployment:** Kubernetes DaemonSet or standalone Docker container  
**Language:** Python  
**Footprint:** < 128MB RAM, < 0.1 CPU per node

```
┌─────────────────────────────────────────┐
│              Cluster Agent              │
│                                         │
│  ┌───────────┐  ┌────────────────────┐  │
│  │ Collector  │  │ Local Anomaly      │  │
│  │ (metrics,  │  │ Detector           │  │
│  │  logs,     │  │ (z-score, moving   │  │
│  │  events)   │  │  avg, thresholds)  │  │
│  └─────┬─────┘  └────────┬───────────┘  │
│        │                  │              │
│  ┌─────▼──────────────────▼───────────┐  │
│  │         Event Processor            │  │
│  │  - classify severity               │  │
│  │  - deduplicate                     │  │
│  │  - enrich with context             │  │
│  └─────────────┬─────────────────────┘  │
│                │                         │
│  ┌─────────────▼─────────────────────┐  │
│  │      Local Remediation Engine     │  │
│  │  - pre-approved actions only      │  │
│  │  - restart pod, clear tmp, etc.   │  │
│  └─────────────┬─────────────────────┘  │
│                │                         │
│  ┌─────────────▼─────────────────────┐  │
│  │      Upstream Streamer (gRPC)     │  │
│  │  - stream events to region        │  │
│  │  - local queue if disconnected    │  │
│  └───────────────────────────────────┘  │
└─────────────────────────────────────────┘
```

**Key decisions:**
- No LLM at the cluster level — pure rule-based + statistical detection to keep it lightweight
- Local SQLite queue for offline buffering (max 24h retention)
- Collects: node metrics (psutil), k8s events (kubernetes API), docker stats (docker SDK), log tails
- Publishes: structured events (not raw metrics) to region plane

### 2.2 Region Plane

**Deployment:** Kubernetes Deployment (2+ replicas for HA)  
**Language:** Python  
**Footprint:** 512MB–2GB RAM depending on cluster count

```
┌──────────────────────────────────────────────────────┐
│                    Region Plane                      │
│                                                      │
│  ┌──────────────┐                                    │
│  │ gRPC Server  │ ← streams from cluster agents     │
│  └──────┬───────┘                                    │
│         │                                            │
│  ┌──────▼───────────────────────────────────────┐    │
│  │            Event Aggregator                  │    │
│  │  - merge events from all clusters            │    │
│  │  - cross-cluster correlation                 │    │
│  │  - build incident timeline                   │    │
│  └──────┬───────────────────────────────────────┘    │
│         │                                            │
│  ┌──────▼───────────────────────────────────────┐    │
│  │         Strands Agent Orchestrator            │    │
│  │                                               │    │
│  │  ┌─────────┐ ┌────────────┐ ┌─────────────┐  │    │
│  │  │ Triage  │ │ Diagnostics│ │ Remediation  │  │    │
│  │  │ Agent   │ │ Agent      │ │ Agent        │  │    │
│  │  └─────────┘ └────────────┘ └─────────────┘  │    │
│  │  ┌─────────┐ ┌────────────┐                   │    │
│  │  │Capacity │ │ Postmortem │                   │    │
│  │  │ Agent   │ │ Agent      │                   │    │
│  │  └─────────┘ └────────────┘                   │    │
│  │                                               │    │
│  │  Plugins:                                     │    │
│  │  - SafetySteeringHandler                      │    │
│  │  - AuditLogger                                │    │
│  │  - SecretsScanner                             │    │
│  │  - AgentSkills (runbooks)                     │    │
│  └──────┬───────────────────────────────────────┘    │
│         │                                            │
│  ┌──────▼───────┐  ┌────────────┐  ┌─────────────┐  │
│  │ NATS Client  │  │ State Store│  │ Notification │  │
│  │ (→ global)   │  │ (Postgres) │  │ Dispatcher   │  │
│  └──────────────┘  └────────────┘  └─────────────┘  │
└──────────────────────────────────────────────────────┘
```

**Key decisions:**
- This is where the LLM lives — Strands agents run here
- PostgreSQL for incident state, investigation history, audit logs
- Each agent is a Strands `Agent` with its own system prompt and tools
- Triage agent is the entry point; it delegates to specialists via agent-as-tool
- Runbooks loaded as Strands Skills — activated on demand, not in system prompt
- Notification dispatcher is a tool, not a separate service

### 2.3 Global Plane

**Deployment:** Single region, Kubernetes Deployment (HA)  
**Language:** Python + TypeScript (dashboard)  
**Footprint:** 1–4GB RAM

```
┌──────────────────────────────────────────────────────┐
│                    Global Plane                      │
│                                                      │
│  ┌──────────────┐                                    │
│  │ NATS Consumer│ ← events from all region planes   │
│  └──────┬───────┘                                    │
│         │                                            │
│  ┌──────▼───────────────────────────────────────┐    │
│  │       Cross-Region Correlator                │    │
│  │  - correlate incidents across regions         │    │
│  │  - detect cascading failures                  │    │
│  │  - global incident timeline                   │    │
│  └──────┬───────────────────────────────────────┘    │
│         │                                            │
│  ┌──────▼───────────────────────────────────────┐    │
│  │       Global Agent Orchestrator               │    │
│  │  - capacity planning (fleet-wide)             │    │
│  │  - postmortem generation (cross-region)        │    │
│  │  - conversational interface (user-facing)      │    │
│  └──────┬───────────────────────────────────────┘    │
│         │                                            │
│  ┌──────▼──────┐  ┌─────────────┐  ┌─────────────┐  │
│  │ REST API +  │  │ Config      │  │ Global      │  │
│  │ WebSocket   │  │ Push-Down   │  │ State Store │  │
│  │ (dashboard) │  │ (→ regions) │  │ (Postgres)  │  │
│  └─────────────┘  └─────────────┘  └─────────────┘  │
└──────────────────────────────────────────────────────┘
```

**Key decisions:**
- Receives only summarized events — never raw metrics
- Config push-down: thresholds, approved actions, runbooks propagate global → region → cluster
- REST API serves the web dashboard and external integrations
- WebSocket for real-time incident feed and chat interface
- Global Postgres stores cross-region incidents, postmortems, config versions

---

## 3. Data Flow

### 3.1 Event Flow (Up)

```
Node metrics (psutil)  ──┐
K8s events (API)       ──┤
Docker stats (SDK)     ──┼──→ Cluster Agent ──→ Structured Event
Log tails              ──┘         │
                                   │ gRPC stream
                                   ▼
                            Region Plane
                            (aggregate, correlate, investigate)
                                   │
                                   │ NATS publish (summary only)
                                   ▼
                            Global Plane
                            (cross-region correlate, dashboard)
```

### 3.2 Config Flow (Down)

```
Global Plane
  │
  │ NATS publish (config topic)
  ▼
Region Plane
  │ - merges global config with regional overrides
  │
  │ gRPC push
  ▼
Cluster Agent
  │ - applies thresholds, approved actions list
  ▼
Active monitoring with updated rules
```

### 3.3 Event Schema

```json
{
  "event_id": "uuid",
  "timestamp": "ISO-8601",
  "source": {
    "cluster": "prod-cluster-1",
    "region": "us-east-1",
    "node": "ip-10-0-1-42",
    "service": "payment-service",
    "pod": "payment-service-7f8b9c-x4k2p"
  },
  "type": "anomaly | alert | incident | remediation | resolution",
  "severity": "critical | warning | info",
  "category": "cpu | memory | disk | network | pod | deployment | log_error",
  "summary": "CPU usage 94% on payment-service (threshold 80%)",
  "metrics": {
    "current_value": 94.2,
    "threshold": 80.0,
    "baseline": 45.0
  },
  "context": {
    "recent_deployments": ["v2.4.1 deployed 18m ago"],
    "related_events": ["event_id_1", "event_id_2"]
  },
  "remediation": {
    "action_taken": "none | auto_remediated | escalated",
    "action_detail": "..."
  }
}
```

---

## 4. Agent Architecture (Strands)

### 4.1 Agent Composition

```python
# Region-level orchestration pattern

triage_agent = Agent(
    system_prompt="...",
    tools=[classify_severity, deduplicate_alert, route_to_specialist]
)

diagnostics_agent = Agent(
    system_prompt="...",
    tools=[query_metrics, search_logs, get_deployments, get_k8s_events,
           walk_dependency_graph, build_timeline]
)

remediation_agent = Agent(
    system_prompt="...",
    tools=[restart_pod, scale_deployment, rollback_deploy, clear_disk,
           flush_cache, notify_slack]
)

# Triage delegates to specialists via agent-as-tool
@tool
def investigate(event: dict) -> str:
    """Deep-dive root cause analysis."""
    return str(diagnostics_agent(json.dumps(event)))

@tool
def remediate(plan: str) -> str:
    """Execute remediation plan."""
    return str(remediation_agent(plan))

orchestrator = Agent(
    system_prompt="...",
    tools=[investigate, remediate],
    plugins=[SafetyHandler(), AuditLogger(), SecretsScanner(),
             AgentSkills(skills=["./skills/runbook_*"])]
)
```

### 4.2 Steering Hooks

```python
class SafetyHandler(SteeringHandler):
    """Enforced at region plane for all agents."""

    BLOCKED_PATTERNS = [
        r"kubectl delete (namespace|node|cluster)",
        r"DROP (DATABASE|TABLE)",
        r"rm -rf /",
        r"shutdown",
    ]

    APPROVAL_REQUIRED = [
        "rollback_deploy",
        "scale_deployment",
        "modify_config",
    ]

    async def steer_before_tool(self, *, agent, tool_use, **kwargs):
        name = tool_use["name"]
        input_str = str(tool_use["input"])

        # Hard block
        for pattern in self.BLOCKED_PATTERNS:
            if re.search(pattern, input_str, re.IGNORECASE):
                return ToolSteeringAction.deny(
                    f"Blocked: matches destructive pattern '{pattern}'"
                )

        # Approval gate
        if name in self.APPROVAL_REQUIRED:
            return ToolSteeringAction.interrupt(
                reason=f"Action '{name}' requires human approval.",
                details=tool_use["input"]
            )

        return ToolSteeringAction.proceed()
```

### 4.3 Conversation Management

```python
# Multi-turn investigation with sliding window
from strands.agent.conversation_manager import SlidingWindowConversationManager

user_facing_agent = Agent(
    system_prompt="...",
    tools=[investigate, remediate, get_health_summary, get_capacity_forecast],
    conversation_manager=SlidingWindowConversationManager(window_size=20),
    plugins=[SafetyHandler(), AuditLogger()]
)
```

---

## 5. Communication Protocols

### 5.1 Cluster → Region (gRPC)

```protobuf
syntax = "proto3";

service ClusterRegionService {
  // Cluster streams events to region
  rpc StreamEvents(stream ClusterEvent) returns (stream RegionCommand);

  // Cluster pulls config from region
  rpc GetConfig(ConfigRequest) returns (ClusterConfig);

  // Cluster reports health
  rpc Heartbeat(HeartbeatRequest) returns (HeartbeatResponse);
}

message ClusterEvent {
  string event_id = 1;
  string timestamp = 2;
  string cluster_id = 3;
  string type = 4;          // anomaly, alert, remediation, resolution
  string severity = 5;
  string category = 6;
  string summary = 7;
  bytes  payload = 8;       // JSON-encoded full event
}

message RegionCommand {
  string command_id = 1;
  string type = 2;          // update_config, execute_remediation, ack
  bytes  payload = 3;
}

message ClusterConfig {
  map<string, double> thresholds = 1;
  repeated string approved_actions = 2;
  int64 version = 3;
}
```

### 5.2 Region → Global (NATS JetStream)

```
Subjects:
  events.{region_id}.incident    — new/updated incidents
  events.{region_id}.resolution  — resolved incidents
  events.{region_id}.health      — periodic health summary
  config.global.push             — config updates from global
  config.{region_id}.ack         — region acknowledges config
```

**Message format:** JSON-encoded event schema (section 3.3)  
**Retention:** 7 days  
**Delivery:** at-least-once with deduplication by event_id

---

## 6. Data Storage

| Tier | Store | Purpose | Retention |
|---|---|---|---|
| Cluster | SQLite (local) | Event queue buffer when offline | 24 hours |
| Region | PostgreSQL | Incidents, investigations, audit log, agent state | 90 days |
| Region | Redis | Real-time metric cache, dedup window | 1 hour |
| Global | PostgreSQL | Cross-region incidents, postmortems, config versions | 1 year |
| Global | Redis | Dashboard real-time state, WebSocket session | Ephemeral |

---

## 7. Deployment Architecture

### 7.1 Single Cluster (Phase 1)

```yaml
# docker-compose.yml — local dev / single cluster
services:
  agent:
    build: .
    environment:
      - MODE=single_cluster
      - STRANDS_MODEL_PROVIDER=bedrock
      - AWS_REGION=us-east-1
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - ./config:/app/config
      - ./skills:/app/skills
    ports:
      - "8080:8080"   # CLI/API

  postgres:
    image: postgres:16-alpine
    volumes:
      - pgdata:/var/lib/postgresql/data

  redis:
    image: redis:7-alpine
```

### 7.2 Multi-Cluster (Phase 3+)

```yaml
# Helm values — cluster agent (deployed per cluster)
clusterAgent:
  replicaCount: 1
  resources:
    limits:
      memory: 128Mi
      cpu: 100m
  config:
    regionEndpoint: "region-plane.monitoring.svc:50051"
    offlineBufferMaxHours: 24

# Helm values — region plane (deployed per region)
regionPlane:
  replicaCount: 2
  resources:
    limits:
      memory: 2Gi
      cpu: "1"
  config:
    natsUrl: "nats://global-nats.monitoring.svc:4222"
    postgresUrl: "postgresql://..."
    modelProvider: "bedrock"
  agents:
    enabled: [triage, diagnostics, remediation, capacity, postmortem]

# Helm values — global plane (deployed once)
globalPlane:
  replicaCount: 2
  resources:
    limits:
      memory: 4Gi
      cpu: "2"
  config:
    natsUrl: "nats://global-nats.monitoring.svc:4222"
    postgresUrl: "postgresql://..."
  dashboard:
    enabled: true
    port: 443
```

---

## 8. Resilience & Failure Modes

| Failure | Impact | Handling |
|---|---|---|
| Global plane down | No cross-region correlation, no dashboard | Regions operate independently; events queue in NATS |
| Region plane down | No LLM investigation for that region | Cluster agents continue local detection + auto-remediation; events queue locally |
| Cluster agent down | Blind spot on that node | K8s DaemonSet auto-restarts; other nodes still covered |
| LLM provider down | No AI investigation | Fallback to rule-based triage; queue events for retry |
| NATS down | Region ↔ Global disconnected | Both sides buffer; reconcile on reconnect |
| gRPC disconnect | Cluster ↔ Region disconnected | Cluster queues to local SQLite; replays on reconnect |
| PostgreSQL down | No state persistence | Agents continue in-memory; write-ahead to local disk |

---

## 9. Security Architecture

```
┌─────────────────────────────────────────────┐
│                Security Layers              │
│                                             │
│  ┌────────────────────────────────────────┐ │
│  │ L1: Network                            │ │
│  │  - mTLS on all gRPC connections        │ │
│  │  - NATS TLS + auth tokens              │ │
│  │  - K8s NetworkPolicy (agent namespace) │ │
│  └────────────────────────────────────────┘ │
│  ┌────────────────────────────────────────┐ │
│  │ L2: Authentication                     │ │
│  │  - Service accounts (cluster agents)   │ │
│  │  - OIDC / SSO (user-facing API)        │ │
│  │  - API keys (Slack/PagerDuty webhooks) │ │
│  └────────────────────────────────────────┘ │
│  ┌────────────────────────────────────────┐ │
│  │ L3: Authorization (RBAC)               │ │
│  │  - viewer: read health, incidents      │ │
│  │  - operator: approve remediations      │ │
│  │  - admin: modify config, manage agents │ │
│  └────────────────────────────────────────┘ │
│  ┌────────────────────────────────────────┐ │
│  │ L4: Agent Safety                       │ │
│  │  - SteeringHandler (block/approve)     │ │
│  │  - SecretsScanner on all outputs       │ │
│  │  - Audit log (immutable)               │ │
│  │  - Approved actions whitelist          │ │
│  │  - Rate limiting on remediations       │ │
│  └────────────────────────────────────────┘ │
└─────────────────────────────────────────────┘
```

---

## 10. Observability (of the agent system)

| Signal | Tool | What's Tracked |
|---|---|---|
| Traces | OpenTelemetry (Strands built-in) | Every agent invocation, tool call, LLM request |
| Metrics | Prometheus | Events/sec, investigation latency, remediation count, LLM token usage, cost |
| Logs | Structured JSON → stdout | Agent decisions, errors, audit trail |
| Dashboards | Grafana | Agent health, incident trends, cost tracking |
| Alerts | Prometheus Alertmanager | Agent failure, loop detection, cost threshold breach |

---

## 11. Technology Stack Summary

| Layer | Technology |
|---|---|
| Agent framework | Strands Agents SDK (Python) |
| LLM | Amazon Bedrock (Claude) — swappable via Strands providers |
| Cluster ↔ Region | gRPC (grpcio) + protobuf |
| Region ↔ Global | NATS JetStream |
| State store | PostgreSQL 16 |
| Cache | Redis 7 |
| Offline buffer | SQLite |
| Deployment | Helm 3 + Docker Compose (dev) |
| Observability | OpenTelemetry + Prometheus + Grafana |
| Dashboard | TypeScript + React (Phase 5) |
| CI/CD | GitHub Actions |
| IaC | Terraform (cloud infra) + Helm (k8s workloads) |

---

## 12. Interface Contracts

### REST API (Global Plane)

```
GET    /api/v1/health                        — global health summary
GET    /api/v1/regions                       — list regions + status
GET    /api/v1/regions/{id}/clusters         — list clusters in region
GET    /api/v1/incidents                     — list incidents (filterable)
GET    /api/v1/incidents/{id}                — incident detail + timeline
POST   /api/v1/incidents/{id}/approve        — approve pending remediation
POST   /api/v1/chat                          — conversational query
WS     /api/v1/ws/events                     — real-time event stream
GET    /api/v1/capacity/forecast             — capacity forecast
GET    /api/v1/config                        — current global config
PUT    /api/v1/config                        — update global config
```

### CLI Interface (Phase 1)

```
$ sma chat                    — interactive conversational mode
$ sma health                  — quick health summary
$ sma incidents               — list recent incidents
$ sma investigate <event_id>  — deep-dive a specific event
$ sma config show             — show current config
$ sma config set <key> <val>  — update config
```

---

## 13. Constraints & Assumptions

- Kubernetes 1.27+ for cluster agent deployment
- Python 3.11+ for all components
- AWS account with Bedrock access (or alternative LLM provider)
- Cluster agents have read access to K8s API, Docker socket, and node filesystem
- Region plane has network access to all cluster agents in its region
- Global plane has network access to NATS cluster
- LLM cost budget: < $0.50 per incident, < $500/month for 1000 incidents
