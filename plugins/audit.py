"""Audit logger — logs every agent action."""

import json
import os
import threading
import logging
from config_loader import data_path
from models import AuditEntry
from plugins.secrets_scanner import redact

logger = logging.getLogger("sma.audit")

_write_lock = threading.Lock()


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

    with _write_lock, open(data_path("audit.log"), "a") as f:
        f.write(line + "\n")


def get_recent_actions(limit: int = 20) -> list[dict]:
    """Read recent audit log entries."""
    path = data_path("audit.log")
    if not os.path.exists(path):
        return []
    with open(path) as f:
        lines = f.read().strip().split("\n")
    entries = []
    for line in lines[-limit:]:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries
