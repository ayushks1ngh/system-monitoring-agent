# Design Doc: Remediation

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** REM-1 through REM-5  
**Phase:** 1 (auto-remediation + approval gates), 2 (runbooks, rollback)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

The remediation agent executes fixes — either autonomously for pre-approved actions or with human approval for dangerous ones. It's the most safety-critical component. Every action is rate-limited, audited, and reversible where possible.

---

## 2. Remediation Agent Design

```
Diagnostics Agent output (root cause + recommendation)
       │
       ▼
┌──────────────────────────────────────────────────┐
│           Remediation Agent (Strands)             │
│                                                   │
│  System Prompt:                                   │
│  "You are a remediation specialist. Given a root  │
│   cause analysis, determine the safest fix and    │
│   execute it. Always prefer the least disruptive  │
│   action. Never execute destructive operations    │
│   without approval..."                            │
│                                                   │
│  Tools:                                           │
│  ┌──────────────┐ ┌───────────────────────────┐   │
│  │ restart_pod  │ │ scale_deployment          │   │
│  │ clear_disk   │ │ rollback_deploy           │   │
│  │ flush_cache  │ │ modify_resource_limits    │   │
│  │ drain_node   │ │ execute_runbook_step      │   │
│  │ notify_slack │ │ create_incident_ticket    │   │
│  └──────────────┘ └───────────────────────────┘   │
│                                                   │
│  Plugins:                                         │
│  - SafetySteeringHandler (block/approve/rate-limit│
│  - AuditLogger                                    │
│  - AgentSkills (runbooks)                         │
└──────────────────────────────────────────────────┘
```

---

## 3. Action Classification

Actions are classified into three tiers based on risk:

```yaml
# config/approved_actions.yaml
actions:
  auto_approved:  # No human needed — cluster agent can execute
    - restart_pod
    - clear_tmp_files
    - flush_cache
    - rotate_logs

  approval_required:  # Human must confirm
    - scale_deployment
    - rollback_deploy
    - modify_resource_limits
    - drain_node

  blocked:  # Never allowed via agent
    - delete_namespace
    - delete_node
    - drop_database
    - modify_network_policy
    - delete_persistent_volume
```

---

## 4. Remediation Tools

### 4.1 Auto-Approved Actions (REM-1)

```python
@tool
def restart_pod(namespace: str, pod_name: str) -> str:
    """Restart a Kubernetes pod by deleting it (controller recreates it).
    Auto-approved action — no human confirmation needed."""
    v1 = kubernetes.client.CoreV1Api()
    v1.delete_namespaced_pod(name=pod_name, namespace=namespace)
    return f"Pod {pod_name} deleted in {namespace}. Controller will recreate it."

@tool
def clear_disk(path: str = "/tmp", older_than_hours: int = 24) -> str:
    """Clear temporary files older than N hours to free disk space.
    Only operates on /tmp and /var/log/tmp. Auto-approved."""
    SAFE_PATHS = ["/tmp", "/var/tmp", "/var/log/tmp"]
    if path not in SAFE_PATHS:
        return f"Refused: {path} is not in the safe paths list."
    # ... delete old files, return bytes freed
    ...

@tool
def flush_cache(service: str) -> str:
    """Flush Redis cache for a service. Auto-approved."""
    ...
```

### 4.2 Approval-Required Actions (REM-2)

These use Strands' `interrupt()` mechanism:

```python
@tool
def scale_deployment(namespace: str, deployment: str, replicas: int) -> str:
    """Scale a Kubernetes deployment to N replicas. Requires human approval."""
    apps_v1 = kubernetes.client.AppsV1Api()
    apps_v1.patch_namespaced_deployment_scale(
        name=deployment, namespace=namespace,
        body={"spec": {"replicas": replicas}}
    )
    return f"Scaled {deployment} to {replicas} replicas in {namespace}."

@tool
def rollback_deploy(namespace: str, deployment: str) -> str:
    """Rollback a Kubernetes deployment to the previous revision. Requires approval."""
    # kubectl rollout undo equivalent
    apps_v1 = kubernetes.client.AppsV1Api()
    # Patch with rollback annotation
    ...
    return f"Rolled back {deployment} in {namespace} to previous revision."
```

The `SafetySteeringHandler` (from ARD) intercepts these and triggers approval:

```python
# In SafetySteeringHandler.steer_before_tool:
if name in self.APPROVAL_REQUIRED:
    return ToolSteeringAction.interrupt(
        reason=f"⚠️ Action '{name}' requires approval.\n"
               f"Details: {json.dumps(tool_use['input'], indent=2)}\n"
               f"Reply 'approve' to proceed or 'deny' to cancel."
    )
```

---

## 5. Rate Limiting (REM-5)

Prevents remediation storms (e.g., restart loop, scaling oscillation).

```python
class RemediationRateLimiter:
    """Rate-limit remediation actions per service."""

    def __init__(self):
        self.actions: dict[str, list[float]] = {}  # key → list of timestamps

    LIMITS = {
        "restart_pod":       {"max": 3, "window_seconds": 600},   # 3 per 10 min
        "scale_deployment":  {"max": 2, "window_seconds": 1800},  # 2 per 30 min
        "rollback_deploy":   {"max": 1, "window_seconds": 3600},  # 1 per hour
        "clear_disk":        {"max": 1, "window_seconds": 3600},  # 1 per hour
        "flush_cache":       {"max": 2, "window_seconds": 600},   # 2 per 10 min
    }

    def check(self, action: str, target: str) -> bool:
        """Returns True if action is allowed, False if rate-limited."""
        key = f"{action}:{target}"
        limit = self.LIMITS.get(action, {"max": 5, "window_seconds": 600})
        now = time.time()

        history = self.actions.get(key, [])
        # Remove expired entries
        history = [t for t in history if now - t < limit["window_seconds"]]

        if len(history) >= limit["max"]:
            return False

        history.append(now)
        self.actions[key] = history
        return True
```

Integrated into the steering handler:

```python
# In SafetySteeringHandler.steer_before_tool:
if not self.rate_limiter.check(name, target):
    return ToolSteeringAction.deny(
        f"Rate-limited: {name} on {target} exceeded "
        f"{limit['max']} actions per {limit['window_seconds']}s."
    )
```

---

## 6. AI-Reasoned Runbook Execution (REM-3) — Phase 2

Runbooks are loaded as Strands Skills. The agent reads the runbook, evaluates current state, and decides which steps to execute.

**Runbook format (markdown):**

```markdown
# skills/runbook_k8s_pod_crash/SKILL.md

# Runbook: Kubernetes Pod Crash Loop

## When to use
Pod is in CrashLoopBackOff state with repeated restarts.

## Investigation Steps
1. Check pod events: `get_k8s_events(namespace, pod_name)`
2. Check pod logs: `search_logs(query="error|fatal|OOMKilled", source="k8s")`
3. Check resource limits: `get_pod_status(namespace, pod_name)` — look at memory/CPU limits vs usage

## Decision Tree
- If OOMKilled → increase memory limit (approval required)
- If application error → check recent deployments, recommend rollback
- If dependency failure → walk dependency graph, fix upstream first
- If image pull error → check image tag and registry access

## Remediation
- OOM: `modify_resource_limits(namespace, deployment, memory="512Mi")`
- Bad deploy: `rollback_deploy(namespace, deployment)`
- Dependency: escalate to dependency owner via `notify_slack`
```

The agent loads this skill contextually and reasons through it:

```python
remediation_agent = Agent(
    system_prompt=REMEDIATION_SYSTEM_PROMPT,
    tools=[restart_pod, scale_deployment, rollback_deploy, ...],
    plugins=[
        SafetyHandler(),
        AuditLogger(),
        AgentSkills(skills=["./skills/runbook_*"])
    ]
)
```

---

## 7. Rollback Strategy (REM-4) — Phase 2

```python
@tool
def rollback_deploy(namespace: str, deployment: str, revision: int = 0) -> str:
    """Rollback a Kubernetes deployment. revision=0 means previous version.
    Requires human approval. Monitors health after rollback."""

    # 1. Record current state (for undo-undo)
    current = get_deployment_status(namespace, deployment)

    # 2. Execute rollback
    apps_v1 = kubernetes.client.AppsV1Api()
    # ... rollback logic

    # 3. Monitor for 60 seconds
    for _ in range(6):
        time.sleep(10)
        status = get_deployment_status(namespace, deployment)
        if status["ready_replicas"] == status["desired_replicas"]:
            return f"Rollback successful. {deployment} is healthy at previous revision."

    return f"Rollback executed but health check inconclusive. Monitor manually."
```

---

## 8. Audit Trail

Every remediation action is logged:

```python
@dataclass
class AuditEntry:
    timestamp: str
    action: str
    target: str           # namespace/deployment/pod
    initiated_by: str     # "agent:triage" | "user:alice"
    approved_by: str      # "auto" | "user:alice" | "blocked"
    result: str           # "success" | "failed" | "rate_limited" | "denied"
    details: dict         # full tool input/output
    incident_id: str      # link to parent incident
```

Stored in region plane PostgreSQL. Immutable (append-only table).

---

## 9. Remediation Agent System Prompt

```python
REMEDIATION_SYSTEM_PROMPT = """You are a remediation specialist for infrastructure incidents.

Given a root cause analysis, determine the safest fix and execute it.

Principles:
1. Least disruptive action first (restart before rollback, rollback before rebuild)
2. One action at a time — verify it worked before trying the next
3. If the first fix doesn't work, escalate to human
4. Always notify the team via Slack after taking action
5. Never execute blocked actions regardless of reasoning

After executing a remediation:
1. Wait 30 seconds
2. Check if the issue is resolved (re-check the original metric)
3. If resolved → close incident, post summary
4. If not resolved → try next option or escalate

Output format:
**Action Taken:** [what you did]
**Result:** [success/failed/pending]
**Verification:** [metric check result]
**Next Step:** [resolved/escalate/try alternative]
"""
```
