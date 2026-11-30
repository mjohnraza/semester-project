"""SQLite-backed persistence for Webz analytics scans.

A single small table stores the last scans (per market, per source, per language
density) so downstream consumers can compute deltas without re-scanning the
corpus.  The store is intentionally minimal and test-scoped.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import settings


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class WebzStore:
    """Thread-safe SQLite store for Webz analytics scans."""

    _SCHEMA = """
    CREATE TABLE IF NOT EXISTS webz_scans (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TEXT NOT NULL,
        bundle TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_webz_scans_at ON webz_scans(created_at);
    """

    def __init__(self, db_path: Optional[str] = None):
        path = Path(db_path or settings.webz_analytics_db_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db_path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(self._SCHEMA)
        self._conn.commit()

    def save_scan(self, bundle: Dict[str, Any], at: Optional[str] = None) -> int:
        with self._lock:
            self._conn.execute(
                "INSERT INTO webz_scans (created_at, bundle) VALUES (?, ?)",
                (at or _now_iso(), json.dumps(bundle, default=str)),
            )
            self._conn.commit()
            return self._conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def list_scans(self, limit: int = 10) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT created_at, bundle FROM webz_scans ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 100)),),
            ).fetchall()
            return [
                {"generated_at": row["created_at"], "bundle": json.loads(row["bundle"]) if row["bundle"] else {}}
                for row in rows
            ]

    def close(self) -> None:
        with self._lock:
            self._conn.close()
