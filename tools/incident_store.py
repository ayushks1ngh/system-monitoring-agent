"""Incident store — persistent SQLite storage for past incidents."""

import sqlite3
import time
import json
import os
import threading
from strands import tool

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "incidents.db")
_local = threading.local()


def _get_conn():
    if not hasattr(_local, "conn"):
        _local.conn = sqlite3.connect(DB_PATH)
        _local.conn.execute("""
            CREATE TABLE IF NOT EXISTS incidents (
                id TEXT PRIMARY KEY,
                timestamp REAL,
                severity TEXT,
                category TEXT,
                summary TEXT,
                root_cause TEXT DEFAULT '',
                resolution TEXT DEFAULT '',
                status TEXT DEFAULT 'open',
                cluster TEXT DEFAULT '',
                region TEXT DEFAULT '',
                details TEXT DEFAULT '{}'
            )
        """)
        _local.conn.commit()
    return _local.conn


def save_incident(incident_id: str, severity: str, category: str, summary: str,
                  root_cause: str = "", resolution: str = "", status: str = "open",
                  cluster: str = "", region: str = "", details: dict = None):
    conn = _get_conn()
    conn.execute(
        """INSERT OR REPLACE INTO incidents
           (id, timestamp, severity, category, summary, root_cause, resolution, status, cluster, region, details)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (incident_id, time.time(), severity, category, summary,
         root_cause, resolution, status, cluster, region, json.dumps(details or {})),
    )
    conn.commit()


def resolve_incident(incident_id: str, resolution: str):
    conn = _get_conn()
    conn.execute(
        "UPDATE incidents SET status='resolved', resolution=?, root_cause=? WHERE id=?",
        (resolution, resolution, incident_id),
    )
    conn.commit()


@tool
def search_past_incidents(query: str, limit: int = 10) -> list:
    """Search past resolved incidents for similar error patterns.
    Returns past root causes and resolutions."""
    conn = _get_conn()
    rows = conn.execute(
        """SELECT id, severity, summary, root_cause, resolution, status, timestamp
           FROM incidents
           WHERE summary LIKE ? OR root_cause LIKE ? OR category LIKE ?
           ORDER BY timestamp DESC LIMIT ?""",
        (f"%{query}%", f"%{query}%", f"%{query}%", limit),
    ).fetchall()
    return [
        {"id": r[0], "severity": r[1], "summary": r[2], "root_cause": r[3],
         "resolution": r[4], "status": r[5], "timestamp": r[6]}
        for r in rows
    ]


@tool
def get_incident_stats(days: int = 30) -> dict:
    """Get incident statistics for the last N days."""
    conn = _get_conn()
    cutoff = time.time() - (days * 86400)
    total = conn.execute("SELECT COUNT(*) FROM incidents WHERE timestamp > ?", (cutoff,)).fetchone()[0]
    resolved = conn.execute("SELECT COUNT(*) FROM incidents WHERE timestamp > ? AND status='resolved'", (cutoff,)).fetchone()[0]
    by_severity = conn.execute(
        "SELECT severity, COUNT(*) FROM incidents WHERE timestamp > ? GROUP BY severity", (cutoff,)
    ).fetchall()
    return {
        "days": days,
        "total": total,
        "resolved": resolved,
        "open": total - resolved,
        "by_severity": {r[0]: r[1] for r in by_severity},
    }
