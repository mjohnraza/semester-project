"""Production cost-control layers for the agent pipeline.

The package is intentionally small and dependency-free so each layer can be
tested in isolation and enabled or disabled through configuration. Names are
resolved lazily to avoid importing the agent package while a submodule is still
initializing.
"""
from __future__ import annotations

import importlib
from typing import Any

_EXPORTS = {
    "TTLCache": ("src.optimization.cache", "TTLCache"),
    "make_cache_key": ("src.optimization.cache", "make_cache_key"),
    "response_cache": ("src.optimization.cache", "response_cache"),
    "retrieval_cache": ("src.optimization.cache", "retrieval_cache"),
    "embedding_cache": ("src.optimization.cache", "embedding_cache"),
    "tool_cache": ("src.optimization.cache", "tool_cache"),
    "ContextEngineer": ("src.optimization.context", "ContextEngineer"),
    "context_engineer": ("src.optimization.context", "context_engineer"),
    "DeterministicPlan": ("src.optimization.deterministic", "DeterministicPlan"),
    "DeterministicRequestRouter": (
        "src.optimization.deterministic",
        "DeterministicRequestRouter",
    ),
    "deterministic_router": ("src.optimization.deterministic", "deterministic_router"),
    "WorkflowGuard": ("src.optimization.guardrails", "WorkflowGuard"),
    "WorkflowLimitExceeded": ("src.optimization.guardrails", "WorkflowLimitExceeded"),
    "WorkflowTimeout": ("src.optimization.guardrails", "WorkflowTimeout"),
    "ModelDecision": ("src.optimization.model_router", "ModelDecision"),
    "ModelTier": ("src.optimization.model_router", "ModelTier"),
    "ModelTierRouter": ("src.optimization.model_router", "ModelTierRouter"),
    "model_tier_router": ("src.optimization.model_router", "model_tier_router"),
    "RepeatedToolCallError": ("src.optimization.tool_guard", "RepeatedToolCallError"),
    "ToolCallGuard": ("src.optimization.tool_guard", "ToolCallGuard"),
    "ToolOutputInvalidError": ("src.optimization.tool_guard", "ToolOutputInvalidError"),
    "tool_guard": ("src.optimization.tool_guard", "tool_guard"),
}

__all__ = list(_EXPORTS)


def __getattr__(name: str) -> Any:
    try:
        module_name, attribute = _EXPORTS[name]
    except KeyError as exc:
        raise AttributeError(name) from exc
    module = importlib.import_module(module_name)
    value = getattr(module, attribute)
    globals()[name] = value
    return value
