"""Human approval gate — holds risky actions until a person approves or rejects them.

Agents can only *request* an approval. Nothing here is exposed as an agent tool, so an
LLM cannot approve its own action: approval arrives via the CLI, the REST API or Slack.
"""

import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

from models import AuditEntry
from plugins.audit import log_action

TTL_SECONDS = 3600


@dataclass
class PendingApproval:
    action: str
    target: str
    details: str
    execute: Callable[[], str]
    approval_id: str = field(default_factory=lambda: secrets.token_hex(4))
    created_at: float = field(default_factory=time.time)


_lock = threading.Lock()
_pending: dict[str, PendingApproval] = {}


def _drop_expired():
    cutoff = time.time() - TTL_SECONDS
    for aid in [a for a, p in _pending.items() if p.created_at < cutoff]:
        del _pending[aid]


def request_approval(action: str, target: str, details: str, execute: Callable[[], str]) -> str:
    """Queue an action for human approval. Returns the approval id."""
    with _lock:
        _drop_expired()
        for p in _pending.values():
            if (p.action, p.target, p.details) == (action, target, details):
                return p.approval_id
        item = PendingApproval(action, target, details, execute)
        _pending[item.approval_id] = item
    log_action(AuditEntry(action=action, target=target, initiated_by="agent:remediation",
                          result="pending_approval", details=details, incident_id=item.approval_id))
    return item.approval_id


def list_pending() -> list[dict]:
    with _lock:
        _drop_expired()
        return [{"id": p.approval_id, "action": p.action, "target": p.target,
                 "details": p.details, "created_at": p.created_at} for p in _pending.values()]


def resolve(approval_id: str, approve: bool, by: str) -> dict:
    """Approve (and execute) or reject a pending action. Each approval is usable once."""
    with _lock:
        _drop_expired()
        item = _pending.pop(approval_id, None)
    if item is None:
        return {"ok": False, "error": f"No pending approval '{approval_id}' (unknown, used or expired)."}

    log_action(AuditEntry(action=item.action, target=item.target, initiated_by=f"user:{by}",
                          result="approved" if approve else "rejected",
                          details=item.details, incident_id=approval_id))
    if not approve:
        return {"ok": True, "status": "rejected", "result": f"Rejected {item.action} on {item.target}."}
    try:
        return {"ok": True, "status": "approved", "result": item.execute()}
    except Exception as e:
        log_action(AuditEntry(action=item.action, target=item.target, initiated_by=f"user:{by}",
                              result="failed", details=str(e), incident_id=approval_id))
        return {"ok": False, "status": "approved", "error": f"Approved, but execution failed: {e}"}


def handle_cli_command(text: str, by: str) -> str | None:
    """Handle /approvals, /approve ID and /reject ID. Returns None for anything else."""
    parts = text.split()
    if not parts or parts[0] not in ("/approvals", "/approve", "/reject"):
        return None
    if parts[0] == "/approvals":
        rows = list_pending()
        return "\n".join(f"{r['id']}  {r['action']}  {r['target']}  {r['details']}" for r in rows) \
            or "No pending approvals."
    if len(parts) != 2:
        return f"Usage: {parts[0]} ID"
    out = resolve(parts[1], approve=parts[0] == "/approve", by=by)
    return out.get("result") or out.get("error", "")
