"""Layer 7: workflow guardrails and early exit.

Limits are enforced in orchestration, not only in prompts: a maximum stage
count, a per-stage timeout, and a total request deadline. Callers can degrade to
the best partial state instead of letting a stuck agent run until the process or
the bill stops it.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Awaitable, Callable, List, Optional

from src.config import settings


class WorkflowLimitExceeded(RuntimeError):
    """Raised when the workflow reaches its configured maximum stage count."""


class WorkflowTimeout(RuntimeError):
    """Raised when the total workflow deadline is exhausted."""


class WorkflowGuard:
    """Enforce stage count and time budgets for one request."""

    def __init__(
        self,
        max_steps: Optional[int] = None,
        step_timeout_seconds: Optional[float] = None,
        total_timeout_seconds: Optional[float] = None,
    ) -> None:
        self.max_steps = max(1, int(settings.agent_max_steps if max_steps is None else max_steps))
        self.step_timeout_seconds = max(
            0.1,
            float(
                settings.agent_step_timeout_seconds
                if step_timeout_seconds is None
                else step_timeout_seconds
            ),
        )
        self.total_timeout_seconds = max(
            0.1,
            float(
                settings.agent_total_timeout_seconds
                if total_timeout_seconds is None
                else total_timeout_seconds
            ),
        )
        self._started = time.monotonic()
        self.steps = 0
        self.completed_stages: List[str] = []

    @property
    def elapsed_seconds(self) -> float:
        return time.monotonic() - self._started

    @property
    def remaining_seconds(self) -> float:
        return self.total_timeout_seconds - self.elapsed_seconds

    def check_budget(self, stage: str) -> float:
        if self.steps >= self.max_steps:
            raise WorkflowLimitExceeded(
                f"Workflow stopped before '{stage}': maximum of {self.max_steps} stages reached."
            )
        remaining = self.remaining_seconds
        if remaining <= 0:
            raise WorkflowTimeout(
                f"Workflow stopped before '{stage}': total timeout of "
                f"{self.total_timeout_seconds:g}s exhausted."
            )
        return min(self.step_timeout_seconds, remaining)

    async def run(
        self,
        stage: str,
        factory: Callable[[], Awaitable[Any]],
    ) -> Any:
        """Run one stage under the stage and total time budgets."""
        timeout = self.check_budget(stage)
        self.steps += 1
        try:
            result = await asyncio.wait_for(factory(), timeout=timeout)
        except asyncio.TimeoutError as exc:
            raise WorkflowTimeout(
                f"Workflow stage '{stage}' exceeded {timeout:g}s."
            ) from exc
        self.completed_stages.append(stage)
        return result

    def summary(self) -> dict:
        return {
            "steps": self.steps,
            "max_steps": self.max_steps,
            "elapsed_seconds": round(self.elapsed_seconds, 3),
            "total_timeout_seconds": self.total_timeout_seconds,
            "completed_stages": list(self.completed_stages),
        }
