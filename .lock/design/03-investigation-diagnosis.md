# Design Doc: Investigation & Diagnosis

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** DIA-1 through DIA-5  
**Phase:** 1 (core RCA + conversational), 2 (timeline, dependency graph, history)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

The investigation layer is where the LLM shines. When the anomaly detector or triage agent flags an issue, the diagnostics agent performs automated root cause analysis by correlating logs, metrics, deployments, and config changes — then presents findings conversationally.

---

## 2. Diagnostics Agent Design

```
Event from Triage Agent
       │
       ▼
┌──────────────────────────────────────────────┐
│            Diagnostics Agent (Strands)        │
│                                               │
│  System Prompt:                               │
│  "You are an expert SRE investigating an      │
│   infrastructure incident. Use the available  │
│   tools to gather evidence, correlate data,   │
│   and identify the root cause..."             │
│                                               │
│  Tools available:                             │
│  ┌──────────────┐ ┌────────────────────────┐  │
│  │ query_metrics │ │ search_logs            │  │
│  │ get_k8s_events│ │ get_recent_deployments │  │
│  │ get_pod_status│ │ get_config_changes     │  │
│  │ get_docker_   │ │ walk_dependency_graph  │  │
│  │   status      │ │ build_timeline         │  │
│  │ query_        │ │ search_past_incidents  │  │
│  │   prometheus  │ │                        │  │
│  └──────────────┘ └────────────────────────┘  │
│                                               │
│  Output: RCA Report                           │
└──────────────────────────────────────────────┘
```

### System Prompt

```python
DIAGNOSTICS_SYSTEM_PROMPT = """You are an expert Site Reliability Engineer investigating an infrastructure incident.

Your investigation process:
1. Understand the alert — what metric, what service, what severity
2. Gather evidence — check metrics, logs, recent deployments, config changes
3. Correlate — look for causal relationships (deploy → error spike, config change → connection failure)
4. Walk dependencies — if service A is failing, check its dependencies (database, cache, upstream)
5. Build timeline — order events chronologically to find the trigger
6. Conclude — identify root cause with evidence

Rules:
- Always check recent deployments and config changes first — they cause most incidents
- Look at the actual error messages in logs, not just metric values
- If a service depends on another, check the dependency before blaming the service
- Be specific: name the commit, the config key, the exact error
- If you can't determine root cause, say so and list what you've ruled out

Output format:
**Root Cause:** [one sentence]
**Evidence:** [bullet points of key findings]
**Timeline:** [chronological events]
**Impact:** [what's affected]
**Recommendation:** [specific fix]
**Confidence:** [high/medium/low]
"""
```

---

## 3. Root Cause Analysis Flow (DIA-1)

The agent autonomously decides which tools to call based on the event context:

```
Input: "CPU 94% on payment-service pod"
  │
  ├─→ Agent calls: get_recent_deployments(hours=2)
  │   Result: "v2.4.1 deployed 18 min ago"
  │
  ├─→ Agent calls: search_logs(query="error", source="k8s", minutes=30)
  │   Result: "N+1 query detected in /checkout handler"
  │
  ├─→ Agent calls: query_metrics(metric="db_query_count", minutes=60)
  │   Result: "3x increase in query count post-deploy"
  │
  ├─→ Agent calls: get_config_changes(hours=2)
  │   Result: "No config changes"
  │
  └─→ Agent concludes:
      Root Cause: Deployment v2.4.1 introduced N+1 query in /checkout
      Evidence: 3x DB query increase, CPU spike correlates with deploy time
      Recommendation: Rollback to v2.4.0 or hotfix the query
      Confidence: High
```

---

## 4. Incident Timeline Builder (DIA-2) — Phase 2

```python
@tool
def build_timeline(service: str, minutes: int = 60) -> list:
    """Build a chronological timeline of events for a service and its dependencies.
    Includes deployments, config changes, metric anomalies, log errors, and k8s events."""

    events = []

    # Gather from all sources
    deployments = get_recent_deployments(hours=minutes/60)
    config_changes = get_config_changes(hours=minutes/60)
    k8s_events = get_k8s_events(namespace="default", minutes=minutes)
    anomalies = get_recent_anomalies(service=service, minutes=minutes)
    log_errors = search_logs(query="error|fatal|panic", minutes=minutes)

    # Merge and sort chronologically
    for d in deployments:
        events.append({"time": d["timestamp"], "type": "deployment", "detail": d})
    for c in config_changes:
        events.append({"time": c["timestamp"], "type": "config_change", "detail": c})
    for k in k8s_events:
        events.append({"time": k["timestamp"], "type": "k8s_event", "detail": k})
    for a in anomalies:
        events.append({"time": a["timestamp"], "type": "anomaly", "detail": a})
    for l in log_errors:
        events.append({"time": l["timestamp"], "type": "log_error", "detail": l})

    return sorted(events, key=lambda e: e["time"])
```

**Example output the agent sees:**

```
14:02 [deployment]    payment-service v2.4.1 deployed by @alice
14:03 [k8s_event]     pod payment-service-7f8b9c rolling update started
14:05 [anomaly]       db_query_count z-score=4.2 (3x baseline)
14:07 [anomaly]       cpu_percent=94% on payment-service (threshold 80%)
14:08 [log_error]     "Slow query warning: SELECT * FROM orders WHERE..."
14:12 [anomaly]       p99_latency=450ms on /checkout (baseline 120ms)
```

---

## 5. Dependency Graph Walking (DIA-3) — Phase 2

```python
@tool
def walk_dependency_graph(service: str, depth: int = 3) -> dict:
    """Walk the service dependency graph to check health of dependencies.
    Returns health status of each dependency up to N levels deep."""

    graph = load_service_graph()  # from config/services.yaml
    result = {"service": service, "dependencies": []}

    def walk(svc: str, current_depth: int):
        if current_depth > depth:
            return None
        deps = graph.get(svc, {}).get("depends_on", [])
        dep_health = []
        for dep in deps:
            health = check_service_health(dep)  # calls get_pod_status, get_metrics
            dep_health.append({
                "service": dep,
                "healthy": health["healthy"],
                "issues": health.get("issues", []),
                "dependencies": walk(dep, current_depth + 1)
            })
        return dep_health

    result["dependencies"] = walk(service, 1)
    return result
```

**Example: agent investigates payment-service latency:**

```
payment-service (unhealthy: high CPU)
├── postgres-primary (unhealthy: connection pool exhausted)
│   └── [root cause likely here]
└── redis-cache (healthy)
```

---

## 6. Past Incident Search (DIA-4) — Phase 2

```python
@tool
def search_past_incidents(error_pattern: str, limit: int = 5) -> list:
    """Search past resolved incidents for similar error patterns.
    Returns past root causes and resolutions for similar issues."""

    # Query region plane PostgreSQL
    incidents = db.query("""
        SELECT summary, root_cause, resolution, resolved_at
        FROM incidents
        WHERE status = 'resolved'
          AND (summary ILIKE %s OR root_cause ILIKE %s)
        ORDER BY resolved_at DESC
        LIMIT %s
    """, [f"%{error_pattern}%", f"%{error_pattern}%", limit])

    return [{"summary": i.summary, "root_cause": i.root_cause,
             "resolution": i.resolution, "when": i.resolved_at} for i in incidents]
```

---

## 7. Conversational Investigation (DIA-5)

The user-facing agent wraps the diagnostics agent with conversation memory:

```python
user_agent = Agent(
    system_prompt="""You are a system monitoring assistant. Users will ask about
    infrastructure health and incidents. Use your tools to investigate.
    Be conversational — users may ask follow-up questions like
    "dig deeper into the database" or "what about the cache?"
    Maintain context from previous turns.""",
    tools=[investigate, get_health_summary, search_logs, query_metrics,
           get_pod_status, get_recent_deployments],
    conversation_manager=SlidingWindowConversationManager(window_size=20)
)
```

**Multi-turn example:**

```
User: "Why is the API slow?"
Agent: [calls investigate] "API gateway p99 latency is 450ms. The payment-service
       downstream has high CPU (94%). A deployment v2.4.1 went out 18 min ago."

User: "What changed in that deployment?"
Agent: [calls get_recent_deployments] "Commit abc123 by @alice: 'Add order history
       to checkout page'. Changed 3 files in payment-service/handlers/checkout.py"

User: "Check the database query patterns"
Agent: [calls query_metrics, search_logs] "DB query count tripled post-deploy.
       Slow query log shows: SELECT * FROM orders WHERE user_id=... executed
       per-item instead of batched. Classic N+1 query."
```

---

## 8. Investigation Limits

| Parameter | Value | Rationale |
|---|---|---|
| max_iterations per investigation | 8 | Prevent infinite tool-calling loops |
| max_tokens per investigation | 4000 (output) | Keep cost < $0.50 |
| investigation timeout | 120 seconds | User shouldn't wait longer |
| max tools called per turn | 5 | Focus the investigation |
| conversation window | 20 messages | Enough for deep multi-turn |
