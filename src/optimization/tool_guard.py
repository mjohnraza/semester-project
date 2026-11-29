"""Layer 4: tool-call optimisation.

Before a tool is invoked the guard checks the cache, prevents repeated identical
calls inside a short window, validates the returned shape, and caches successful
results. This keeps external API cost and latency bounded.
"""
from __future__ import annotations

import json
import threading
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional

from src.config import settings
from src.optimization.cache import make_cache_key, tool_cache


class ToolLoopDetectedError(RuntimeError):
    """Raised when the same tool call is repeated inside the guard window."""


class RepeatedToolCallError(ToolLoopDetectedError):
    """Backward-compatible alias for loop detection."""


class ToolOutputInvalidError(ValueError):
    """Raised when a tool result does not match the expected shape."""


class ToolCallGuard:
    """Pre-check, validate, and cache tool calls."""

    def __init__(self) -> None:
        self._calls: Dict[str, List[float]] = {}
        self._lock = threading.Lock()

    def _key(self, tool_name: str, args: Dict[str, Any]) -> str:
        return make_cache_key("tool", tool_name, args)

    def _check_loop(self, key: str, tool_name: str) -> None:
        now = time.monotonic()
        window_start = now - settings.tool_loop_window_seconds
        with self._lock:
            timestamps = [stamp for stamp in self._calls.get(key, []) if stamp >= window_start]
            if len(timestamps) >= settings.tool_loop_max_repeats:
                self._calls[key] = timestamps
                raise RepeatedToolCallError(
                    f"Tool '{tool_name}' was called with identical arguments "
                    f"{len(timestamps)} times in {settings.tool_loop_window_seconds:g}s."
                )
            timestamps.append(now)
            self._calls[key] = timestamps

    @staticmethod
    def _validate(
        tool_name: str,
        result: Any,
        validator: Optional[Callable[[Any], bool]],
    ) -> Any:
        if validator is not None and not validator(result):
            raise ToolOutputInvalidError(
                f"Tool '{tool_name}' returned an unexpected result shape: "
                f"{type(result).__name__}."
            )
        return result

    def run_sync(
        self,
        tool_name: str,
        args: Dict[str, Any],
        factory: Callable[[], Any],
        validator: Optional[Callable[[Any], bool]] = None,
    ) -> Any:
        key = self._key(tool_name, args)
        cached = tool_cache.get(key)
        if cached is not None:
            return cached
        self._check_loop(key, tool_name)
        result = self._validate(tool_name, factory(), validator)
        tool_cache.set(key, result)
        return result

    async def run_async(
        self,
        tool_name: str,
        args: Dict[str, Any],
        factory: Callable[[], Awaitable[Any]],
        validator: Optional[Callable[[Any], bool]] = None,
    ) -> Any:
        key = self._key(tool_name, args)
        cached = tool_cache.get(key)
        if cached is not None:
            return cached
        self._check_loop(key, tool_name)
        result = self._validate(tool_name, await factory(), validator)
        tool_cache.set(key, result)
        return result

    def reset(self) -> None:
        """Clear loop records (used by tests and after a full cache reset)."""
        with self._lock:
            self._calls.clear()

    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "tracked_calls": len(self._calls),
                "window_seconds": settings.tool_loop_window_seconds,
                "max_repeats": settings.tool_loop_max_repeats,
            }


tool_guard = ToolCallGuard()


def stable_args(args: Dict[str, Any]) -> str:
    """Expose stable argument serialisation for diagnostics."""
    return json.dumps(args, sort_keys=True, default=str, separators=(",", ":"))
