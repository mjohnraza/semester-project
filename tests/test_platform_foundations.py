from __future__ import annotations

import json
import uuid

import pytest
from pydantic_ai import PromptedOutput
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel

from src.agents.ai_runtime import (
    RequirementAdvisor,
    bind_usage_sink,
    release_usage_sink,
    token_cost_usd,
)
from src.agents.persistence import WorkflowStore, build_checkpointer
from src.config import settings


def _fresh_circuit():
    from src.agents.ai_runtime import ProviderCircuitBreaker

    return ProviderCircuitBreaker()


def test_workflow_store_round_trip(tmp_path):
    store = WorkflowStore(str(tmp_path / "runs.sqlite3"))
    store.save_run("t1", "a query", {"items": [], "audit_trace_id": "t1"})
    assert store.get_run("t1")["query"] == "a query"
    assert store.list_runs()[0]["trace_id"] == "t1"


def test_durable_checkpointer_can_be_built_off_loop(tmp_path):
    saver = build_checkpointer(str(tmp_path / "checkpoints.sqlite3"))
    assert saver is not None
    assert hasattr(saver, "aget_tuple")


@pytest.mark.asyncio
async def test_advisor_records_usage_and_cost(monkeypatch):
    monkeypatch.setattr(settings, "ai_agent_output_mode", "prompted")
    monkeypatch.setattr(settings, "ai_agent_cache_enabled", False)
    monkeypatch.setattr(settings, "ai_agent_input_cost_per_1k", 1.0)
    monkeypatch.setattr(settings, "ai_agent_output_cost_per_1k", 2.0)

    async def model_fn(messages, info):
        return ModelResponse(
            parts=[TextPart('{"category": "AI Tools", "notes": ""}')]
        )

    sink = {}
    token = bind_usage_sink(sink)
    try:
        advisor = RequirementAdvisor(FunctionModel(model_fn), circuit=_fresh_circuit())
        await advisor.advise("need an ai tool", {}, "trace")
    finally:
        release_usage_sink(token)

    assert sink["requests"] == 1
    assert sink["total_tokens"] > 0
    assert token_cost_usd(sink) > 0


@pytest.mark.asyncio
async def test_token_budget_skips_model_calls(monkeypatch):
    monkeypatch.setattr(settings, "ai_agent_output_mode", "prompted")
    monkeypatch.setattr(settings, "ai_agent_cache_enabled", False)
    monkeypatch.setattr(settings, "ai_agent_token_budget", 10)

    calls = {"n": 0}

    async def model_fn(messages, info):
        calls["n"] += 1
        return ModelResponse(parts=[TextPart('{"category": "AI Tools"}')])

    sink = {"total_tokens": 10}
    token = bind_usage_sink(sink)
    try:
        advisor = RequirementAdvisor(FunctionModel(model_fn), circuit=_fresh_circuit())
        assert await advisor.advise("query", {}, "trace") is None
    finally:
        release_usage_sink(token)
    assert calls["n"] == 0


@pytest.mark.asyncio
async def test_advisor_cache_reuses_identical_prompt(monkeypatch):
    monkeypatch.setattr(settings, "ai_agent_output_mode", "prompted")
    monkeypatch.setattr(settings, "ai_agent_cache_enabled", True)

    calls = {"n": 0}

    async def model_fn(messages, info):
        calls["n"] += 1
        return ModelResponse(parts=[TextPart('{"category": "AI Tools"}')])

    prompt = f"cache probe {uuid.uuid4().hex}"
    first = RequirementAdvisor(FunctionModel(model_fn), circuit=_fresh_circuit())
    await first.advise(prompt, {}, "trace")
    second = RequirementAdvisor(FunctionModel(model_fn), circuit=_fresh_circuit())
    await second.advise(prompt, {}, "trace")
    assert calls["n"] == 1

    from src.optimization.cache import tool_cache

    tool_cache.clear()
