# Design Doc: Agent Self-Observability

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** OBS-1 through OBS-4  
**Phase:** 1 (health monitoring), 2 (tracing, cost tracking, accuracy)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

The monitoring agent itself needs monitoring. If the agent loops infinitely, burns tokens, or silently fails, nobody is watching the infrastructure. This layer uses Strands' built-in OpenTelemetry support plus custom health checks.

---

## 2. Observability Stack

```
┌──────────────────────────────────────────┐
│          Agent Process                   │
│                                          │
│  Strands Agent ──→ OpenTelemetry SDK     │
│       │                  │               │
│       │            ┌─────▼──────┐        │
│       │            │ OTLP       │        │
│       │            │ Exporter   │        │
│       │            └─────┬──────┘        │
│       │                  │               │
│  ┌────▼────┐             │               │
│  │ Health  │             │               │
│  │ Monitor │             │               │
│  └────┬────┘             │               │
└───────┼──────────────────┼───────────────┘
        │                  │
        ▼                  ▼
   Prometheus         OTLP Collector
   /metrics           (Jaeger / Tempo)
        │                  │
        ▼                  ▼
     Grafana           Trace UI
   (dashboards)       (investigation)
```

---

## 3. OpenTelemetry Traces (OBS-1)

Strands has built-in OTEL support. Every agent invocation, tool call, and LLM request is traced automatically.

```python
from strands import Agent

agent = Agent(
    system_prompt="...",
    tools=[...],
    trace_attributes={
        "service.name": "system-monitoring-agent",
        "deployment.environment": os.getenv("ENV", "development"),
        "agent.tier": "region",  # cluster | region | global
        "agent.region": os.getenv("REGION_ID", "local"),
    }
)
```

**What's traced automatically by Strands:**
- Agent invocation (start/end, duration)
- Each tool call (name, input, output, duration)
- LLM requests (model, tokens in/out, latency)
- Errors and retries

**Custom spans for our domain:**

```python
from opentelemetry import trace

tracer = trace.get_tracer("sma")

async def investigate_incident(event: Event):
    with tracer.start_as_current_span("investigate_incident") as span:
        span.set_attribute("incident.id", event.event_id)
        span.set_attribute("incident.severity", event.severity)
        span.set_attribute("incident.service", event.source.service)

        result = diagnostics_agent(event.to_prompt())

        span.set_attribute("investigation.tools_called", result.tool_count)
        span.set_attribute("investigation.root_cause_found", result.has_root_cause)
        return result
```

---

## 4. Cost Tracking (OBS-2)

```python
class CostTracker:
    """Track LLM token usage and estimated cost per incident."""

    PRICING = {
        # per 1K tokens (input / output)
        "anthropic.claude-3-5-sonnet": {"input": 0.003, "output": 0.015},
        "anthropic.claude-3-haiku":    {"input": 0.00025, "output": 0.00125},
        "gpt-4":                       {"input": 0.03, "output": 0.06},
    }

    def __init__(self):
        self.incidents: dict[str, dict] = {}  # incident_id → token counts

    def record(self, incident_id: str, model: str, input_tokens: int, output_tokens: int):
        if incident_id not in self.incidents:
            self.incidents[incident_id] = {"input_tokens": 0, "output_tokens": 0, "model": model}

        self.incidents[incident_id]["input_tokens"] += input_tokens
        self.incidents[incident_id]["output_tokens"] += output_tokens

    def get_cost(self, incident_id: str) -> float:
        data = self.incidents.get(incident_id)
        if not data:
            return 0.0
        pricing = self.PRICING.get(data["model"], {"input": 0.01, "output": 0.03})
        return (
            (data["input_tokens"] / 1000) * pricing["input"] +
            (data["output_tokens"] / 1000) * pricing["output"]
        )

    def get_total_cost(self, hours: int = 24) -> float:
        """Total cost across all incidents in the last N hours."""
        return sum(self.get_cost(iid) for iid in self.incidents)
```

**Prometheus metrics:**

```python
from prometheus_client import Counter, Histogram, Gauge

# Token usage
tokens_used = Counter(
    "sma_llm_tokens_total",
    "Total LLM tokens used",
    ["model", "direction"]  # direction: input/output
)

# Cost
cost_per_incident = Histogram(
    "sma_incident_cost_dollars",
    "LLM cost per incident investigation",
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0]
)

# Active investigations
active_investigations = Gauge(
    "sma_active_investigations",
    "Number of currently running investigations"
)
```

---

## 5. Agent Health Monitoring (OBS-3)

```python
class AgentHealthMonitor:
    """Monitor the agent system itself for failures and loops."""

    def __init__(self):
        self.last_heartbeat: dict[str, float] = {}
        self.loop_detector = LoopDetector()

    async def check_health(self) -> dict:
        """Returns health status of all agent components."""
        return {
            "collectors": self._check_collectors(),
            "agents": self._check_agents(),
            "upstream": self._check_upstream(),
            "llm_provider": self._check_llm(),
            "database": self._check_db(),
        }

    def _check_agents(self) -> dict:
        """Check if agents are responsive and not looping."""
        status = {}
        for agent_name in ["triage", "diagnostics", "remediation"]:
            last = self.last_heartbeat.get(agent_name, 0)
            age = time.time() - last
            status[agent_name] = {
                "healthy": age < 120,  # heard from in last 2 min
                "last_seen_seconds_ago": round(age),
                "loop_detected": self.loop_detector.is_looping(agent_name),
            }
        return status

    def _check_llm(self) -> dict:
        """Check if LLM provider is reachable."""
        try:
            # Lightweight ping — single token completion
            start = time.time()
            test_agent = Agent(system_prompt="Reply with 'ok'.")
            result = test_agent("ping")
            latency = time.time() - start
            return {"healthy": True, "latency_ms": round(latency * 1000)}
        except Exception as e:
            return {"healthy": False, "error": str(e)}


class LoopDetector:
    """Detect when an agent is calling the same tool repeatedly."""

    def __init__(self, max_repeats: int = 5, window_seconds: int = 60):
        self.max_repeats = max_repeats
        self.window = window_seconds
        self.calls: dict[str, list[tuple[str, float]]] = {}  # agent → [(tool, timestamp)]

    def record_call(self, agent_name: str, tool_name: str):
        if agent_name not in self.calls:
            self.calls[agent_name] = []
        self.calls[agent_name].append((tool_name, time.time()))

    def is_looping(self, agent_name: str) -> bool:
        calls = self.calls.get(agent_name, [])
        now = time.time()
        recent = [c for c in calls if now - c[1] < self.window]

        if len(recent) < self.max_repeats:
            return False

        # Check if last N calls are the same tool
        last_n = [c[0] for c in recent[-self.max_repeats:]]
        return len(set(last_n)) == 1  # all same tool = loop
```

**Prometheus metrics:**

```python
agent_health = Gauge(
    "sma_agent_healthy",
    "Whether agent component is healthy (1=yes, 0=no)",
    ["component"]  # triage, diagnostics, remediation, collectors, llm
)

investigation_duration = Histogram(
    "sma_investigation_duration_seconds",
    "Time to complete an investigation",
    buckets=[5, 10, 30, 60, 120, 300]
)

loop_detected = Counter(
    "sma_agent_loop_detected_total",
    "Number of times agent loop was detected",
    ["agent"]
)

events_processed = Counter(
    "sma_events_processed_total",
    "Total events processed",
    ["severity", "category"]
)

remediations_executed = Counter(
    "sma_remediations_total",
    "Total remediations executed",
    ["action", "result"]  # result: success, failed, blocked, rate_limited
)
```

---

## 6. Investigation Accuracy Tracking (OBS-4) — Phase 4

Track whether the agent's root cause analysis was correct:

```python
@dataclass
class AccuracyFeedback:
    incident_id: str
    agent_root_cause: str
    actual_root_cause: str      # filled by human after resolution
    was_correct: bool
    feedback_by: str
    timestamp: float

class AccuracyTracker:
    """Track investigation accuracy over time."""

    async def record_feedback(self, feedback: AccuracyFeedback):
        await self.db.execute(
            "INSERT INTO accuracy_feedback VALUES ($1,$2,$3,$4,$5,$6)",
            feedback.incident_id, feedback.agent_root_cause,
            feedback.actual_root_cause, feedback.was_correct,
            feedback.feedback_by, feedback.timestamp
        )

    async def get_accuracy(self, days: int = 30) -> dict:
        rows = await self.db.fetch("""
            SELECT was_correct, COUNT(*) as cnt
            FROM accuracy_feedback
            WHERE timestamp > $1
            GROUP BY was_correct
        """, time.time() - days * 86400)

        total = sum(r["cnt"] for r in rows)
        correct = next((r["cnt"] for r in rows if r["was_correct"]), 0)

        return {
            "accuracy_pct": round(correct / total * 100, 1) if total > 0 else 0,
            "total_reviewed": total,
            "correct": correct,
            "incorrect": total - correct,
        }
```

**Feedback collection via Slack:**

```
Agent: "Incident #1042 resolved. Root cause: N+1 query in v2.4.1.
        Was this analysis correct? [👍 Correct] [👎 Incorrect]"
```

---

## 7. Grafana Dashboard Panels

| Panel | Metric | Type |
|---|---|---|
| Agent Health | `sma_agent_healthy` | Status map |
| Events/min | `rate(sma_events_processed_total[5m])` | Time series |
| Investigation Latency | `sma_investigation_duration_seconds` | Histogram |
| LLM Cost (24h) | `sum(sma_incident_cost_dollars)` | Stat |
| Tokens Used (24h) | `sum(sma_llm_tokens_total)` | Stat |
| Remediations | `sma_remediations_total` by result | Stacked bar |
| Loop Detections | `sma_agent_loop_detected_total` | Counter |
| Accuracy (30d) | Custom query on accuracy_feedback | Gauge |

---

## 8. Health Endpoint

```python
@app.get("/healthz")
async def healthz():
    """Kubernetes liveness probe."""
    return {"status": "ok"}

@app.get("/readyz")
async def readyz():
    """Kubernetes readiness probe. Checks all dependencies."""
    health = await health_monitor.check_health()
    all_healthy = all(
        v.get("healthy", False) if isinstance(v, dict) else True
        for v in health.values()
    )
    status_code = 200 if all_healthy else 503
    return JSONResponse(content=health, status_code=status_code)

@app.get("/metrics")
async def metrics():
    """Prometheus metrics endpoint."""
    return Response(
        content=generate_latest(),
        media_type="text/plain"
    )
```
