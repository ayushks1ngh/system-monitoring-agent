"""Audit logger — logs every agent action."""

import json
import time
import logging
from pathlib import Path
from models import AuditEntry
from plugins.secrets_scanner import redact

logger = logging.getLogger("sma.audit")

AUDIT_LOG_PATH = Path(__file__).parent.parent / "audit.log"


def log_action(entry: AuditEntry):
    """Append an audit entry to the log file."""
    record = {
        "timestamp": entry.timestamp,
        "action": entry.action,
        "target": redact(entry.target),
        "initiated_by": entry.initiated_by,
        "result": entry.result,
        "details": redact(entry.details)[:500],
        "incident_id": entry.incident_id,
    }
    line = json.dumps(record)
    logger.info(line)

    with open(AUDIT_LOG_PATH, "a") as f:
        f.write(line + "\n")


def get_recent_actions(limit: int = 20) -> list[dict]:
    """Read recent audit log entries."""
    if not AUDIT_LOG_PATH.exists():
        return []
    lines = AUDIT_LOG_PATH.read_text().strip().split("\n")
    entries = []
    for line in lines[-limit:]:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries
