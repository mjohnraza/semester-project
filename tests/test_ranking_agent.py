"""Tests for constraint filtering and optional vLLM reranking in RankingAgent."""
import pytest

from src.agents.ranking_agent import RankingAgent
from src.agents.state import AgentState
from src.models.product import (
    DigitalProduct,
    PricingDetail,
    PricingModel,
    ProductCategory,
)
from src.models.query import UserQuery


def _product(
    product_id: str,
    *,
    price: float | None = 0.0,
    pricing_model: PricingModel = PricingModel.OPEN_SOURCE,
    license_name: str | None = "Apache-2.0",
) -> DigitalProduct:
    return DigitalProduct(
        id=product_id,
        name=product_id,
        tagline="tagline",
        category=ProductCategory.VECTOR_DATABASES,
        description="description",
        features=["HNSW Vector Indexing"],
        pricing=PricingDetail(
            model=pricing_model,
            starting_price_usd_monthly=price,
            free_tier_available=True,
        ),
        license=license_name,
        source_url=f"https://example.com/{product_id}",
    )


class _ReverseClient:
    """Stub that reports itself enabled and reverses the incoming order."""

    enabled = True
    model_name = "semester-lora"

    async def rerank(self, query, candidates):
        return [product.id for product, _score in reversed(candidates)]


class _FailingClient:
    enabled = True
    model_name = "semester-lora"

    async def rerank(self, query, candidates):
        raise RuntimeError("vLLM unreachable")


class _DisabledClient:
    enabled = False
    model_name = "semester-lora"


def _state(query: UserQuery, candidates) -> AgentState:
    return AgentState(trace_id="trace", query=query, retrieved_candidates=candidates)


@pytest.mark.asyncio
async def test_vllm_order_is_applied_and_reported():
    agent = RankingAgent()
    agent.vllm_client = _ReverseClient()
    query = UserQuery(raw_query="open-source vector db", include_web_search=False)
    candidates = [(_product("first"), 0.9), (_product("second"), 0.5)]

    state = await agent.process(_state(query, candidates))

    assert [item.product.id for item in state.ranked_items] == ["second", "first"]
    assert [item.rank for item in state.ranked_items] == [1, 2]
    assert state.model_adapter_used == "semester-lora"


@pytest.mark.asyncio
async def test_vllm_failure_falls_back_to_heuristic_ranking():
    agent = RankingAgent()
    agent.vllm_client = _FailingClient()
    query = UserQuery(raw_query="open-source vector db", include_web_search=False)
    candidates = [(_product("first"), 0.9), (_product("second"), 0.5)]

    state = await agent.process(_state(query, candidates))

    assert [item.product.id for item in state.ranked_items] == ["first", "second"]
    assert state.model_adapter_used == "deterministic-fallback-ranker-timeout"
    assert any(
        "deterministic ranking retained" in note for note in state.audit_notes
    )


@pytest.mark.asyncio
async def test_explicit_deterministic_choice_skips_the_model():
    agent = RankingAgent()
    agent.vllm_client = _ReverseClient()
    query = UserQuery(
        raw_query="open-source vector db", include_web_search=False, ranker="deterministic"
    )
    candidates = [(_product("first"), 0.9), (_product("second"), 0.5)]

    state = await agent.process(_state(query, candidates))

    assert [item.product.id for item in state.ranked_items] == ["first", "second"]
    assert state.model_adapter_used == "deterministic-requested"


@pytest.mark.asyncio
async def test_explicit_lora_choice_without_an_adapter_says_so():
    agent = RankingAgent()
    agent.vllm_client = _DisabledClient()
    query = UserQuery(raw_query="open-source vector db", include_web_search=False, ranker="lora")

    state = await agent.process(_state(query, [(_product("first"), 0.9)]))

    assert state.model_adapter_used == "lora-not-configured"
    assert any("LoRA requested" in note for note in state.audit_notes)


@pytest.mark.asyncio
async def test_explicit_lora_failure_is_labelled_lora_not_auto():
    agent = RankingAgent()
    agent.vllm_client = _FailingClient()
    query = UserQuery(raw_query="open-source vector db", include_web_search=False, ranker="lora")

    state = await agent.process(_state(query, [(_product("first"), 0.9)]))

    assert state.model_adapter_used == "lora-timeout"
    assert any("Model reranking timed out" in note for note in state.audit_notes)


@pytest.mark.asyncio
async def test_ineligible_candidates_are_dropped_before_ranking():
    agent = RankingAgent()
    agent.vllm_client = _DisabledClient()
    query = UserQuery(
        raw_query="open-source only",
        must_have_open_source=True,
        include_web_search=False,
    )
    proprietary = _product(
        "proprietary", pricing_model=PricingModel.PAID, license_name="Proprietary"
    )

    state = await agent.process(
        _state(query, [(_product("oss"), 0.5), (proprietary, 0.99)])
    )

    assert [item.product.id for item in state.ranked_items] == ["oss"]
    assert state.model_adapter_used == "heuristic-only"


@pytest.mark.asyncio
async def test_no_eligible_candidates_produces_empty_ranking():
    agent = RankingAgent()
    agent.vllm_client = _DisabledClient()
    query = UserQuery(
        raw_query="course recommendations",
        category=ProductCategory.ONLINE_COURSES,
        include_web_search=False,
    )

    state = await agent.process(_state(query, [(_product("oss"), 0.5)]))

    assert state.ranked_items == []
    assert any("mandatory constraints" in note for note in state.audit_notes)
