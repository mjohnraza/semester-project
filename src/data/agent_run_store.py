"""Durable trace of chat agent runs (chains and customer-profile drafts).

The chat UI creates a run when it proposes a multi-step chain or starts a
customer-profile draft, then patches each step as the human approves, declines,
or the tool finishes. The observability dashboard reads the same records, so a
run that is visible in the chat is also visible in the dashboard without
depending on an external tracing backend.
"""
from __future__ import annotations

import json
import secrets
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import settings
from src.data.persistence import atomic_write_json

_TERMINAL_STEP_STATES = {"completed", "declined", "failed"}
_TERMINAL_RUN_STATES = {"completed", "declined", "attention", "failed"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgentRunStore:
    """Stores agent runs scoped by owner user_id."""

    def __init__(self, data_file: Optional[str] = None):
        self.data_file = Path(data_file or settings.agent_run_data_file)
        self._lock = threading.RLock()
        self._items: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        with self._lock:
            if not self.data_file.exists():
                self._items = []
                return
            try:
                raw = json.loads(self.data_file.read_text(encoding="utf-8"))
                self._items = [entry for entry in raw if isinstance(entry, dict)]
            except Exception:
                self._items = []

    def _save(self) -> None:
        atomic_write_json(self.data_file, self._items)

    def list_for_user(self, user_id: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self._lock:
            items = [item for item in self._items if item.get("user_id") == user_id]
            return deepcopy(items[: max(1, limit)])

    def get_for_user(self, user_id: str, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            for item in self._items:
                if item.get("user_id") == user_id and item.get("id") == run_id:
                    return deepcopy(item)
            return None

    def create_for_user(
        self,
        user_id: str,
        title: str,
        prompt: str,
        kind: str,
        steps: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        with self._lock:
            now = _now()
            run = {
                "id": f"run_{secrets.token_hex(6)}",
                "user_id": user_id,
                "title": (title or "Chat run").strip()[:160],
                "prompt": (prompt or "").strip()[:2000],
                "kind": kind,
                "status": "running",
                "created_at": now,
                "updated_at": now,
                "steps": [
                    {
                        "id": str(step.get("id") or f"step_{index + 1}")[:64],
                        "tool": str(step.get("tool") or "")[:48],
                        "label": str(step.get("label") or "")[:120],
                        "status": str(step.get("status") or "pending")[:32],
                        "detail": None,
                        "updated_at": now,
                    }
                    for index, step in enumerate(steps)
                ],
            }
            self._items.insert(0, run)
            self._save()
            return deepcopy(run)

    def update_step(
        self,
        user_id: str,
        run_id: str,
        step_id: str,
        status: str,
        detail: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            run = self._find(user_id, run_id)
            if run is None:
                return None
            # A closed run never reopens: a late tool reply must not resurrect
            # steps the human already walked away from.
            if run.get("ended_at"):
                return deepcopy(run)
            step = next(
                (entry for entry in run.get("steps", []) if entry.get("id") == step_id),
                None,
            )
            if step is None:
                return None
            step["status"] = status
            if detail is not None:
                step["detail"] = detail[:4000]
            step["updated_at"] = _now()
            self._refresh_run_status(run)
            self._save()
            return deepcopy(run)

    def update_run(
        self,
        user_id: str,
        run_id: str,
        status: str,
        detail: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        with self._lock:
            run = self._find(user_id, run_id)
            if run is None:
                return None
            if run.get("ended_at"):
                # Closing a chain or artifact is final: no late response may
                # change its status, in either direction.
                return deepcopy(run)
            run["status"] = status
            if status in _TERMINAL_RUN_STATES:
                run["ended_at"] = run.get("ended_at") or _now()
            if detail is not None:
                run["detail"] = detail[:4000]
            run["updated_at"] = _now()
            self._save()
            return deepcopy(run)

    def _find(self, user_id: str, run_id: str) -> Optional[Dict[str, Any]]:
        return next(
            (
                item
                for item in self._items
                if item.get("user_id") == user_id and item.get("id") == run_id
            ),
            None,
        )

    @staticmethod
    def _refresh_run_status(run: Dict[str, Any]) -> None:
        """Derive the run status from its steps; never claim more than happened."""
        steps = run.get("steps", [])
        states = {step.get("status") for step in steps}
        if "failed" in states:
            run["status"] = "attention"
        elif steps and all(state in _TERMINAL_STEP_STATES for state in states):
            run["status"] = "completed"
        else:
            run["status"] = "running"
        run["updated_at"] = _now()


agent_run_store = AgentRunStore()
