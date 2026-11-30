"""Durable workflow state: SQLite checkpoints plus persisted run responses.

The graph checkpoints every super-step; this module also keeps a small queryable
table of completed runs so the API can serve an audit trail, resume a crashed
run, and export a decision memo without re-running the workflow.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import asyncio

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflow_runs (
    trace_id TEXT PRIMARY KEY,
    query TEXT NOT NULL,
    status TEXT NOT NULL,
    response_json TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class WorkflowStore:
    def __init__(self, path: str) -> None:
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.execute(_SCHEMA)
        self._conn.commit()

    def save_run(self, trace_id: str, query: str, response: Dict[str, Any], status: str = "completed") -> None:
        self._conn.execute(
            """
            INSERT INTO workflow_runs (trace_id, query, status, response_json)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(trace_id) DO UPDATE SET
                status=excluded.status,
                response_json=excluded.response_json,
                updated_at=CURRENT_TIMESTAMP
            """,
            (trace_id, query, status, json.dumps(response, default=str)),
        )
        self._conn.commit()

    def get_run(self, trace_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT trace_id, query, status, response_json, created_at, updated_at "
            "FROM workflow_runs WHERE trace_id = ?",
            (trace_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "trace_id": row[0],
            "query": row[1],
            "status": row[2],
            "response": json.loads(row[3]) if row[3] else None,
            "created_at": row[4],
            "updated_at": row[5],
        }

    def list_runs(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT trace_id, query, status, created_at FROM workflow_runs "
            "ORDER BY created_at DESC LIMIT ?",
            (max(1, min(limit, 100)),),
        ).fetchall()
        return [
            {"trace_id": r[0], "query": r[1], "status": r[2], "created_at": r[3]}
            for r in rows
        ]


class AsyncSqliteCheckpointAdapter(BaseCheckpointSaver):
    """Expose the synchronous SqliteSaver to LangGraph's async execution.

    ``SqliteSaver`` has no async methods and ``AsyncSqliteSaver`` needs a running
    event loop at construction. This adapter is safe to build at import time and
    runs each blocking operation in a worker thread.
    """

    def __init__(self, saver: SqliteSaver) -> None:
        super().__init__(serde=saver.serde)
        self._saver = saver

    def get_tuple(self, config):
        return self._saver.get_tuple(config)

    def put(self, config, checkpoint, metadata, new_versions):
        return self._saver.put(config, checkpoint, metadata, new_versions)

    def put_writes(self, config, writes, task_id, task_path=""):
        return self._saver.put_writes(config, writes, task_id, task_path)

    def list(self, config, *, filter=None, before=None, limit=None):
        return self._saver.list(config, filter=filter, before=before, limit=limit)

    def delete_thread(self, thread_id):
        return self._saver.delete_thread(thread_id)

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self._saver.get_tuple, config)

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(
            self._saver.put, config, checkpoint, metadata, new_versions
        )

    async def aput_writes(self, config, writes, task_id, task_path=""):
        return await asyncio.to_thread(
            self._saver.put_writes, config, writes, task_id, task_path
        )

    async def alist(self, config, *, filter=None, before=None, limit=None):
        iterator = await asyncio.to_thread(
            self._saver.list, config, filter=filter, before=before, limit=limit
        )
        while True:
            try:
                item = await asyncio.to_thread(next, iterator)
            except StopIteration:
                break
            yield item

    async def adelete_thread(self, thread_id):
        return await asyncio.to_thread(self._saver.delete_thread, thread_id)


def build_checkpointer(path: Optional[str]) -> Any:
    """Return a durable SQLite checkpointer when configured, else memory."""
    if not path:
        return MemorySaver()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    return AsyncSqliteCheckpointAdapter(SqliteSaver(conn))
