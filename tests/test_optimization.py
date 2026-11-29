"""Tests for deterministic routing, model tiering, caching, tool guards, and limits."""
import asyncio
import time

import pytest

from src.config import settings
from src.data.loader import catalog
from src.models.product import ProductCategory
from src.models.query import UserQuery
from src.agents.orchestrator import AgenticWorkflowOrchestrator
from src.optimization.cache import TTLCache
from src.optimization.context import context_engineer
from src.optimization.deterministic import deterministic_router
from src.optimization.guardrails import WorkflowGuard, WorkflowLimitExceeded, WorkflowTimeout
from src.optimization.model_router import ModelTier, model_tier_router
from src.optimization.tool_guard import (
    RepeatedToolCallError,
    ToolOutputInvalidError,
    tool_guard,
)
from src.retrieval.hybrid_retriever import HybridRetriever


def test_deterministic_exact_id_lookup():
    plan = deterministic_router.plan(
        UserQuery(raw_query="show me qdrant-vector-db details"),
        catalog.get_all(),
    )
    assert plan.handled is True
    assert plan.intent == "product_lookup"
    assert [product.id for product, _score in plan.candidates] == ["qdrant-vector-db"]


def test_deterministic_multiple_id_lookup():
    plan = deterministic_router.plan(
        UserQuery(raw_query="compare qdrant-vector-db and pinecone-vector-db"),
        catalog.get_all(),
    )
    assert [product.id for product, _score in plan.candidates] == [
        "qdrant-vector-db",
        "pinecone-vector-db",
    ]


def test_deterministic_structured_filter():
    query = UserQuery(
        raw_query="list open source vector databases under $50",
        category=ProductCategory.VECTOR_DATABASES,
        max_monthly_budget=50.0,
        must_have_open_source=True,
    )
    plan = deterministic_router.plan(query, catalog.get_all())
    assert plan.handled is True
    assert plan.candidates
    assert all(product.category == ProductCategory.VECTOR_DATABASES for product, _ in plan.candidates)


def test_deterministic_does_not_catch_reasoning_request():
    plan = deterministic_router.plan(
        UserQuery(raw_query="Best browser automation tool for testing"),
        catalog.get_all(),
    )
    assert plan.handled is False


def test_deterministic_can_be_disabled(monkeypatch):
    monkeypatch.setattr(settings, "deterministic_first_enabled", False)
    plan = deterministic_router.plan(
        UserQuery(raw_query="show me qdrant-vector-db details"),
        catalog.get_all(),
    )
    assert plan.handled is False


def test_model_tier_routes_small_and_large():
    small_query = UserQuery(raw_query="compare vector databases", top_k=5)
    small = model_tier_router.select(small_query, candidate_count=3)
    assert small.tier is ModelTier.SMALL
    assert small.model == settings.vllm_model

    large_query = UserQuery(
        raw_query=(
            "recommend an open source vector database for a production RAG system "
            "with hybrid search, metadata filtering, horizontal scaling, low latency, "
            "a managed cloud option, strong documentation, active community support, "
            "and a predictable monthly budget for a small engineering team"
        ),
        category=ProductCategory.VECTOR_DATABASES,
        max_monthly_budget=200.0,
        must_have_open_source=True,
        required_features=["hybrid search", "metadata filtering"],
        preferred_tech_stack=["python"],
        top_k=10,
    )
    large = model_tier_router.select(large_query, candidate_count=20)
    assert large.tier is ModelTier.LARGE


def test_model_tier_aliases(monkeypatch):
    monkeypatch.setattr(settings, "model_tier_small", "small-served-model")
    decision = model_tier_router.select(
        UserQuery(raw_query="list products"), candidate_count=2
    )
    assert decision.model == "small-served-model"


def test_ttl_cache_returns_copies_and_expires():
    cache = TTLCache(ttl_seconds=60, max_entries=4)
    cache.set("key", {"items": [1]})
    first = cache.get("key")
    first["items"].append(2)
    assert cache.get("key") == {"items": [1]}
    cache.invalidate("key")
    assert cache.get("key") is None

    short = TTLCache(ttl_seconds=0.01)
    short.set("key", "value")
    time.sleep(0.03)
    assert short.get("key") is None


def test_tool_guard_caches_and_detects_loops(monkeypatch):
    monkeypatch.setattr(settings, "cache_enabled", False)
    monkeypatch.setattr(settings, "tool_loop_max_repeats", 2)
    tool_guard.reset()
    calls = []

    def factory():
        calls.append(1)
        return {"ok": True}

    tool_guard.run_sync("test-tool", {"arg": 1}, factory, validator=lambda value: value["ok"])
    tool_guard.run_sync("test-tool", {"arg": 1}, factory, validator=lambda value: value["ok"])
    with pytest.raises(RepeatedToolCallError):
        tool_guard.run_sync("test-tool", {"arg": 1}, factory, validator=lambda value: value["ok"])
    assert len(calls) == 2


def test_tool_guard_validates_output(monkeypatch):
    monkeypatch.setattr(settings, "cache_enabled", False)
    tool_guard.reset()
    with pytest.raises(ToolOutputInvalidError):
        tool_guard.run_sync(
            "invalid-tool",
            {"arg": 1},
            lambda: {"wrong": True},
            validator=lambda value: "expected" in value,
        )


@pytest.mark.asyncio
async def test_workflow_guard_enforces_stage_limit():
    guard = WorkflowGuard(max_steps=1, step_timeout_seconds=1, total_timeout_seconds=5)
    assert await guard.run("first", lambda: asyncio.sleep(0, result="ok")) == "ok"
    with pytest.raises(WorkflowLimitExceeded):
        await guard.run("second", lambda: asyncio.sleep(0, result="ok"))


@pytest.mark.asyncio
async def test_workflow_guard_enforces_timeout():
    guard = WorkflowGuard(max_steps=2, step_timeout_seconds=0.2, total_timeout_seconds=1)
    with pytest.raises(WorkflowTimeout):
        await guard.run("slow", lambda: asyncio.sleep(0.5, result="late"))


@pytest.mark.asyncio
async def test_orchestrator_deterministic_path_and_cache():
    workflow = AgenticWorkflowOrchestrator()
    query = UserQuery(raw_query="show me pinecone-vector-db details")

    first = await workflow.run_workflow(query)
    assert first.deterministic is True
    assert first.cache_hit is False
    assert first.model_adapter_used == "deterministic-no-model"
    assert first.items and first.items[0].product.id == "pinecone-vector-db"

    second = await workflow.run_workflow(query)
    assert second.cache_hit is True
    assert second.execution_time_ms == 0.0
    assert second.original_query == first.original_query


@pytest.mark.asyncio
async def test_orchestrator_refresh_clears_response_cache():
    workflow = AgenticWorkflowOrchestrator()
    query = UserQuery(raw_query="show me chroma-vector-db details")
    await workflow.run_workflow(query)
    workflow.refresh_retriever()
    refreshed = await workflow.run_workflow(query)
    assert refreshed.cache_hit is False


@pytest.mark.asyncio
async def test_retrieval_cache_reuses_result():
    retriever = HybridRetriever()
    query = UserQuery(raw_query="vector database with metadata filtering", top_k=5)
    first = await retriever.retrieve(query)
    second = await retriever.retrieve(query)
    assert [product.id for product, _score in first] == [
        product.id for product, _score in second
    ]


def test_context_engineer_keeps_only_surviving_evidence():
    query = UserQuery(raw_query="show me qdrant-vector-db details")
    qdrant = catalog.get_by_id("qdrant-vector-db")
    pinecone = catalog.get_by_id("pinecone-vector-db")
    state = type(
        "State",
        (),
        {
            "query": query,
            "retrieved_candidates": [(qdrant, 1.0)],
            "crawled_evidence": [
                {"product": qdrant, "url": "https://qdrant.tech", "raw": "x" * 1000},
                {"product": pinecone, "url": "https://pinecone.io", "raw": "y" * 1000},
            ],
            "audit_notes": [f"note {index}" for index in range(100)],
            "context_summary": {},
        },
    )()
    compacted = context_engineer.compact(state)
    assert [entry["product"].id for entry in compacted.crawled_evidence] == ["qdrant-vector-db"]
    assert len(compacted.audit_notes) <= settings.context_max_notes
    assert compacted.context_summary["candidate_ids"] == ["qdrant-vector-db"]
