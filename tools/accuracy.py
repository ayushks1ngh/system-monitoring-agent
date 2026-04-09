"""Investigation accuracy tracker — feedback loop."""

import sqlite3
import time
import os
import threading
from strands import tool

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "accuracy.db")
_local = threading.local()


def _get_conn():
    if not hasattr(_local, "conn"):
        _local.conn = sqlite3.connect(DB_PATH)
        _local.conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                incident_id TEXT PRIMARY KEY,
                agent_root_cause TEXT,
                was_correct INTEGER,
                actual_cause TEXT DEFAULT '',
                feedback_by TEXT DEFAULT '',
                timestamp REAL
            )
        """)
        _local.conn.commit()
    return _local.conn


def record_feedback(incident_id: str, agent_root_cause: str, was_correct: bool,
                    actual_cause: str = "", feedback_by: str = ""):
    conn = _get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO feedback VALUES (?, ?, ?, ?, ?, ?)",
        (incident_id, agent_root_cause, int(was_correct), actual_cause, feedback_by, time.time()),
    )
    conn.commit()


@tool
def get_investigation_accuracy(days: int = 30) -> dict:
    """Get investigation accuracy stats for the last N days."""
    conn = _get_conn()
    cutoff = time.time() - (days * 86400)
    rows = conn.execute(
        "SELECT was_correct, COUNT(*) FROM feedback WHERE timestamp > ? GROUP BY was_correct",
        (cutoff,),
    ).fetchall()
    total = sum(r[1] for r in rows)
    correct = next((r[1] for r in rows if r[0] == 1), 0)
    return {
        "days": days,
        "total_reviewed": total,
        "correct": correct,
        "incorrect": total - correct,
        "accuracy_pct": round(correct / total * 100, 1) if total > 0 else 0,
    }


@tool
def submit_accuracy_feedback(incident_id: str, was_correct: bool,
                             actual_cause: str = "", feedback_by: str = "") -> str:
    """Submit feedback on whether the agent's root cause analysis was correct.
    was_correct: true if the agent identified the right root cause."""
    record_feedback(incident_id, "", was_correct, actual_cause, feedback_by)
    return f"Feedback recorded for {incident_id}: {'correct' if was_correct else 'incorrect'}"
