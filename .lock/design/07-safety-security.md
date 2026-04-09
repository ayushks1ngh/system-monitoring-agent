# Design Doc: Safety & Security

**Created:** Thursday, 2026-04-09 08:19 CDT  
**Feature Area:** SEC-1 through SEC-6  
**Phase:** 1 (core safety), 2 (RBAC, multi-tenancy)  
**References:** [prd.md](../prd.md) | [ard.md](../ard.md)

---

## 1. Overview

The agent has access to infrastructure — it can restart pods, scale deployments, and read logs. Safety is not optional. This design doc covers the four security layers: destructive command blocking, secrets redaction, audit logging, and access control.

---

## 2. Security Layers

```
┌─────────────────────────────────────────┐
│ L1: Destructive Command Blocking (SEC-1)│  ← SteeringHandler
├─────────────────────────────────────────┤
│ L2: Secrets Redaction (SEC-2)           │  ← Output filter
├─────────────────────────────────────────┤
│ L3: Audit Logging (SEC-3)              │  ← Every action logged
├─────────────────────────────────────────┤
│ L4: Approved Actions Whitelist (SEC-6)  │  ← Config-driven
├─────────────────────────────────────────┤
│ L5: RBAC (SEC-4) — Phase 2             │  ← Role-based approval
├─────────────────────────────────────────┤
│ L6: Multi-Tenancy (SEC-5) — Phase 4    │  ← Team isolation
└─────────────────────────────────────────┘
```

---

## 3. Destructive Command Blocking (SEC-1)

Implemented as a Strands `SteeringHandler` that intercepts every tool call.

```python
import re
from strands.vended_plugins.steering import SteeringHandler, ToolSteeringAction

class SafetySteeringHandler(SteeringHandler):
    """Block destructive commands, require approval for risky ones."""

    BLOCKED_PATTERNS = [
        r"kubectl\s+delete\s+(namespace|node|clusterrole)",
        r"DROP\s+(DATABASE|TABLE|SCHEMA)",
        r"rm\s+-rf\s+/(?!tmp|var/tmp)",
        r"shutdown|reboot|halt|poweroff",
        r"iptables\s+-F",
        r"chmod\s+777",
        r"curl.*\|\s*(bash|sh)",
        r"eval\s*\(",
    ]

    BLOCKED_TOOLS = [
        "delete_namespace",
        "delete_node",
        "delete_persistent_volume",
        "modify_network_policy",
        "exec_arbitrary_command",
    ]

    APPROVAL_REQUIRED_TOOLS = [
        "rollback_deploy",
        "scale_deployment",
        "modify_resource_limits",
        "drain_node",
    ]

    async def steer_before_tool(self, *, agent, tool_use, **kwargs):
        name = tool_use["name"]
        input_str = str(tool_use.get("input", ""))

        # Hard block: tool name
        if name in self.BLOCKED_TOOLS:
            return ToolSteeringAction.deny(
                f"BLOCKED: Tool '{name}' is not permitted."
            )

        # Hard block: pattern match on input
        for pattern in self.BLOCKED_PATTERNS:
            if re.search(pattern, input_str, re.IGNORECASE):
                return ToolSteeringAction.deny(
                    f"BLOCKED: Input matches destructive pattern."
                )

        # Approval gate
        if name in self.APPROVAL_REQUIRED_TOOLS:
            return ToolSteeringAction.interrupt(
                reason=f"⚠️ '{name}' requires human approval.",
                details=tool_use["input"]
            )

        # Rate limit check
        if not self.rate_limiter.check(name, input_str):
            return ToolSteeringAction.deny(
                f"RATE LIMITED: Too many '{name}' actions recently."
            )

        return ToolSteeringAction.proceed()
```

---

## 4. Secrets Redaction (SEC-2)

Scans all agent outputs before they reach the user or any notification channel.

```python
import re

class SecretsScanner:
    """Detect and redact secrets from agent outputs."""

    PATTERNS = {
        "aws_access_key":    r"AKIA[0-9A-Z]{16}",
        "aws_secret_key":    r"[A-Za-z0-9/+=]{40}(?=\s|$)",
        "github_token":      r"gh[pousr]_[A-Za-z0-9_]{36,255}",
        "generic_api_key":   r"(?i)(api[_-]?key|apikey|secret[_-]?key)\s*[:=]\s*['\"]?([a-zA-Z0-9_\-]{20,})",
        "private_key":       r"-----BEGIN\s+(RSA\s+|EC\s+|OPENSSH\s+)?PRIVATE KEY-----",
        "jwt":               r"eyJ[A-Za-z0-9-_=]+\.eyJ[A-Za-z0-9-_=]+\.[A-Za-z0-9-_.+/=]*",
        "connection_string": r"(postgres|mysql|mongodb|redis)://[^\s]+@[^\s]+",
        "password_field":    r"(?i)(password|passwd|pwd)\s*[:=]\s*['\"]?([^\s'\"]{8,})",
        "bearer_token":      r"Bearer\s+[A-Za-z0-9\-._~+/]+=*",
    }

    REDACTED = "***REDACTED***"

    @classmethod
    def redact(cls, text: str) -> str:
        """Redact all detected secrets from text."""
        for name, pattern in cls.PATTERNS.items():
            text = re.sub(pattern, f"[{name}:{cls.REDACTED}]", text)
        return text

    @classmethod
    def has_secrets(cls, text: str) -> bool:
        """Check if text contains any secrets."""
        return any(re.search(p, text) for p in cls.PATTERNS.values())
```

**Integration point — applied as post-processing on every agent output:**

```python
class SecretsRedactionPlugin:
    """Strands plugin that redacts secrets from all agent responses."""

    def on_agent_response(self, response: str) -> str:
        redacted = SecretsScanner.redact(response)
        if redacted != response:
            logger.warning("Secrets detected and redacted from agent output")
        return redacted
```

---

## 5. Audit Logging (SEC-3)

Every agent action is logged to an append-only store.

```python
import json
import time
from dataclasses import dataclass, asdict

@dataclass
class AuditEntry:
    timestamp: float
    event_type: str       # "tool_call" | "tool_result" | "approval" | "denial" | "block"
    agent: str            # "triage" | "diagnostics" | "remediation" | "user_chat"
    action: str           # tool name or action description
    target: str           # namespace/service/pod
    input_summary: str    # truncated input (no secrets)
    output_summary: str   # truncated output (no secrets)
    initiated_by: str     # "agent:auto" | "user:<username>"
    approved_by: str      # "auto" | "user:<username>" | "N/A"
    result: str           # "success" | "failed" | "blocked" | "rate_limited"
    incident_id: str      # parent incident
    cost_tokens: int      # LLM tokens used (if applicable)

class AuditLogger:
    """Append-only audit log. Stored in PostgreSQL at region plane."""

    def __init__(self, db):
        self.db = db

    async def log(self, entry: AuditEntry):
        # Redact before logging
        entry.input_summary = SecretsScanner.redact(entry.input_summary)
        entry.output_summary = SecretsScanner.redact(entry.output_summary)

        await self.db.execute(
            """INSERT INTO audit_log
               (timestamp, event_type, agent, action, target,
                input_summary, output_summary, initiated_by,
                approved_by, result, incident_id, cost_tokens)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)""",
            *asdict(entry).values()
        )

    async def query(self, filters: dict, limit: int = 100) -> list[AuditEntry]:
        """Query audit log with filters (time range, agent, action, result)."""
        ...
```

**Strands hook integration:**

```python
from strands.hooks import BeforeToolCallEvent, AfterToolCallEvent

def audit_before_tool(event: BeforeToolCallEvent):
    audit_logger.log(AuditEntry(
        timestamp=time.time(),
        event_type="tool_call",
        agent=event.agent.name,
        action=event.tool_use["name"],
        target=str(event.tool_use.get("input", {}).get("namespace", "")),
        input_summary=json.dumps(event.tool_use["input"])[:500],
        output_summary="",
        initiated_by="agent:auto",
        approved_by="pending",
        result="pending",
        incident_id=event.context.get("incident_id", ""),
        cost_tokens=0,
    ))

agent.add_hook(audit_before_tool)
```

---

## 6. Approved Actions Whitelist (SEC-6)

Config-driven list of what the agent is allowed to do:

```yaml
# config/approved_actions.yaml
actions:
  auto_approved:
    - name: restart_pod
      scope: "namespace:production,staging"
      max_per_hour: 10
    - name: clear_tmp_files
      scope: "path:/tmp,/var/tmp"
      max_per_hour: 5
    - name: flush_cache
      scope: "service:*"
      max_per_hour: 5

  approval_required:
    - name: scale_deployment
      scope: "namespace:production"
      approvers: ["oncall", "sre-team"]
    - name: rollback_deploy
      scope: "namespace:production"
      approvers: ["oncall", "sre-team"]
    - name: modify_resource_limits
      scope: "namespace:production"
      approvers: ["sre-team"]

  blocked:
    - name: delete_namespace
    - name: delete_persistent_volume
    - name: modify_network_policy
    - name: exec_arbitrary_command
```

Loaded at startup, refreshed on config push-down from global plane.

---

## 7. RBAC (SEC-4) — Phase 2

```python
@dataclass
class Role:
    name: str
    permissions: list[str]

ROLES = {
    "viewer": Role("viewer", [
        "read:health", "read:incidents", "read:audit_log", "chat:read_only"
    ]),
    "operator": Role("operator", [
        "read:health", "read:incidents", "read:audit_log",
        "chat:full", "approve:remediation", "investigate"
    ]),
    "admin": Role("admin", [
        "read:health", "read:incidents", "read:audit_log",
        "chat:full", "approve:remediation", "investigate",
        "config:write", "manage:agents", "manage:users"
    ]),
}

class RBACMiddleware:
    """Check user permissions before executing actions."""

    def check(self, user: str, permission: str) -> bool:
        role = get_user_role(user)
        return permission in ROLES[role].permissions
```

---

## 8. Multi-Tenancy (SEC-5) — Phase 4

Teams only see services they own:

```yaml
# config/teams.yaml
teams:
  payments:
    namespaces: ["payments-prod", "payments-staging"]
    services: ["payment-service", "billing-service"]
    slack_channel: "#payments-incidents"
    members: ["alice", "bob"]

  platform:
    namespaces: ["*"]  # platform team sees everything
    services: ["*"]
    slack_channel: "#platform-incidents"
    members: ["charlie", "dave"]
```

Enforced at the API/chat layer — agents filter results based on the requesting user's team scope.
