"""Local event queue — SQLite-backed offline buffer for cluster agents."""

import sqlite3
import time
import threading
from models import Event


class LocalEventQueue:
    """SQLite-backed queue. Buffers events when region plane is unreachable."""

    def __init__(self, db_path: str = "events.db", max_age_hours: int = 24):
        self.db_path = db_path
        self.max_age_hours = max_age_hours
        self._local = threading.local()
        self._init_table()

    def _get_conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn"):
            self._local.conn = sqlite3.connect(self.db_path)
        return self._local.conn

    def _init_table(self):
        conn = self._get_conn()
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                timestamp REAL,
                payload TEXT,
                sent INTEGER DEFAULT 0
            )
        """)
        conn.commit()

    def push(self, event: Event):
        conn = self._get_conn()
        conn.execute(
            "INSERT OR IGNORE INTO events (event_id, timestamp, payload) VALUES (?, ?, ?)",
            (event.event_id, event.timestamp, event.to_json()),
        )
        conn.commit()

    def pending(self, limit: int = 100) -> list[Event]:
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT payload FROM events WHERE sent = 0 ORDER BY timestamp LIMIT ?",
            (limit,),
        ).fetchall()
        return [Event.from_json(r[0]) for r in rows]

    def mark_sent(self, event_ids: list[str]):
        conn = self._get_conn()
        conn.executemany(
            "UPDATE events SET sent = 1 WHERE event_id = ?",
            [(eid,) for eid in event_ids],
        )
        conn.commit()

    def cleanup(self):
        cutoff = time.time() - (self.max_age_hours * 3600)
        conn = self._get_conn()
        conn.execute("DELETE FROM events WHERE timestamp < ?", (cutoff,))
        conn.commit()

    def count_pending(self) -> int:
        conn = self._get_conn()
        row = conn.execute("SELECT COUNT(*) FROM events WHERE sent = 0").fetchone()
        return row[0] if row else 0
