"""PydanticAI agents: typed outputs, gap-fill rules, validation failure handling."""
import pytest
from pydantic_ai import NativeOutput, PromptedOutput, ToolOutput
from pydantic_ai.messages import ModelResponse, TextPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.models.test import TestModel

from src.agents.ai_runtime import (
    EvidenceAdvisor,
    ProviderCircuitBreaker,
    RankingAdvisor,
    RequirementAdvisor,
    build_default_model,
    resolve_output_spec,
)
from src.config import settings
from src.agents.contracts import (
    EvidenceReview,
    RankingNarrative,
    RequirementRefinement,
    ResearchPlan,
)
from src.agents.ranking_agent import RankingAgent
from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.state import AgentState
from src.agents.verifier_agent import EvidenceVerificationAgent
from src.data.loader import catalog
from src.models.query import UserQuery
from src.models.recommendation import RecommendationItem


@pytest.fixture(autouse=True)
def _tool_mode_by_default(monkeypatch):
    """TestModel/CustomOutputArgs emit tool calls; per-test cases override this."""
    monkeypatch.setattr(settings, "ai_agent_output_mode", "tool")


class _DisabledVLLM:
    enabled = False
    model_name = "unused"


def _fresh_circuit() -> ProviderCircuitBreaker:
    return ProviderCircuitBreaker(cooldown_seconds=0)


@pytest.mark.asyncio
async def test_requirement_advisor_returns_validated_typed_output():
    advisor = RequirementAdvisor(
        TestModel(
            custom_output_args={
                "category": "AI Tools",
                "max_monthly_budget": 49.5,
                "must_have_open_source": True,
                "preferred_tech_stack": ["python"],
                "required_features": ["SSO"],
                "notes": "clear budget",
            }
        ),
        circuit=_fresh_circuit(),
    )

    result = await advisor.advise("anything", {}, "trace")

    assert isinstance(result, RequirementRefinement)
    assert result.category.value == "AI Tools"
    assert result.max_monthly_budget == 49.5
    assert result.required_features == ["SSO"]


@pytest.mark.asyncio
async def test_requirement_refinement_only_fills_gaps_and_rejects_invented_features():
    advisor = RequirementAdvisor(
        TestModel(
            custom_output_args={
                "category": "AI Tools",
                "max_monthly_budget": 0.0,
                "must_have_open_source": True,
                "preferred_tech_stack": ["python"],
                "required_features": ["SSO", "Quantum Teleportation"],
                "notes": "",
            }
        ),
        circuit=_fresh_circuit(),
    )
    agent = RequirementAnalysisAgent(advisor=advisor)
    query = UserQuery(raw_query="I need a team tool under $25", include_web_search=False)

    state = await agent.process(AgentState(trace_id="trace", query=query))

    # Explicit user budget is never overridden by the model.
    assert state.query.max_monthly_budget == 25.0
    # Missing category and a lexicon feature may be filled.
    assert state.query.category is not None
    assert "SSO" in state.query.required_features
    # A feature outside the curated lexicon never becomes a hard constraint.
    assert "Quantum Teleportation" not in state.query.required_features
    assert "python" in state.query.preferred_tech_stack


@pytest.mark.asyncio
async def test_invalid_structured_output_returns_none_without_raising():
    async def bad_model(messages, info):
        return ModelResponse(parts=[TextPart("this is not the requested schema")])

    advisor = RequirementAdvisor(
        FunctionModel(bad_model),
        circuit=_fresh_circuit(),
    )

    result = await advisor.advise("anything", {}, "trace")

    assert result is None


@pytest.mark.asyncio
async def test_ranking_advisor_notes_cannot_add_products_or_reorder():
    base = catalog.get_all()[0]
    other = catalog.get_all()[1]
    candidates = [(base, 0.9), (other, 0.4)]

    baseline_agent = RankingAgent()
    baseline_agent.vllm_client = _DisabledVLLM()
    baseline_state = await baseline_agent.process(
        AgentState(
            trace_id="trace",
            query=UserQuery(raw_query="open source", include_web_search=False),
            retrieved_candidates=candidates,
        )
    )
    baseline_ids = [item.product.id for item in baseline_state.ranked_items]

    first_id = baseline_ids[0]
    advisor = RankingAdvisor(
        TestModel(
            custom_output_args={
                "notes": [
                    {"product_id": first_id, "key_reason": "Record mentions its features.", "caution": None},
                    {"product_id": "not-a-real-product", "key_reason": "invented", "caution": None},
                ]
            }
        ),
        circuit=_fresh_circuit(),
    )
    agent = RankingAgent(narrative_advisor=advisor)
    agent.vllm_client = _DisabledVLLM()

    state = await agent.process(
        AgentState(
            trace_id="trace",
            query=UserQuery(raw_query="open source", include_web_search=False),
            retrieved_candidates=candidates,
        )
    )

    assert [item.product.id for item in state.ranked_items] == baseline_ids
    assert "Record mentions its features." in state.ranked_items[0].key_reasons
    assert all("invented" not in reason for item in state.ranked_items for reason in item.key_reasons)


@pytest.mark.asyncio
async def test_ranking_survives_advisor_failure():
    async def failing(messages, info):
        raise RuntimeError("provider down")

    agent = RankingAgent(narrative_advisor=RankingAdvisor(FunctionModel(failing), circuit=_fresh_circuit()))
    agent.vllm_client = _DisabledVLLM()
    product = catalog.get_all()[0]

    state = await agent.process(
        AgentState(
            trace_id="trace",
            query=UserQuery(raw_query="open source", include_web_search=False),
            retrieved_candidates=[(product, 0.8)],
        )
    )

    assert [item.product.id for item in state.ranked_items] == [product.id]


@pytest.mark.asyncio
async def test_evidence_review_adds_only_unsupported_concerns():
    product = catalog.get_all()[0]
    item = RecommendationItem(
        product=product,
        rank=1,
        score=90.0,
        semantic_similarity=0.9,
        feature_match_score=0.9,
        budget_fit_score=1.0,
        explanation="grounded",
    )
    advisor = EvidenceAdvisor(
        TestModel(
            custom_output_args={
                "findings": [
                    {"product_id": product.id, "supported": False, "concern": "Price not shown on the page."},
                    {"product_id": product.id, "supported": True, "concern": "should be ignored"},
                ],
                "summary": "one concern",
            }
        ),
        circuit=_fresh_circuit(),
    )
    agent = EvidenceVerificationAgent(review_advisor=advisor)
    state = AgentState(
        trace_id="trace",
        query=UserQuery(raw_query="open source", include_web_search=False),
        ranked_items=[item],
    )

    state = await agent.process(state)

    assert "Model review: Price not shown on the page." in item.uncertain_claims
    assert not any("should be ignored" in claim for claim in item.uncertain_claims)
    assert state.verification_passed is False


@pytest.mark.asyncio
async def test_evidence_review_output_type_is_validated():
    advisor = EvidenceAdvisor(
        TestModel(
            custom_output_args={
                "findings": [{"product_id": "p", "supported": True, "concern": None}],
                "summary": "ok",
            }
        ),
        circuit=_fresh_circuit(),
    )
    review = await advisor.advise("q", [{"id": "p"}], "trace")
    assert isinstance(review, EvidenceReview)


def test_default_model_is_disabled_without_an_endpoint(monkeypatch):
    monkeypatch.setattr(settings, "ai_agent_enabled", False)
    assert build_default_model() is None


def test_output_mode_selects_the_right_pydantic_ai_spec(monkeypatch):
    monkeypatch.setattr(settings, "ai_agent_output_mode", "tool")
    assert isinstance(resolve_output_spec(RequirementRefinement), ToolOutput)
    monkeypatch.setattr(settings, "ai_agent_output_mode", "native")
    assert isinstance(resolve_output_spec(RequirementRefinement), NativeOutput)
    monkeypatch.setattr(settings, "ai_agent_output_mode", "prompted")
    assert isinstance(resolve_output_spec(RequirementRefinement), PromptedOutput)
    # Unknown values fall back to the most portable mode.
    monkeypatch.setattr(settings, "ai_agent_output_mode", "bogus")
    assert isinstance(resolve_output_spec(RequirementRefinement), PromptedOutput)


@pytest.mark.asyncio
async def test_prompted_mode_parses_plain_json_from_a_lora_model(monkeypatch):
    """A vLLM LoRA without tool support can still return typed output."""
    monkeypatch.setattr(settings, "ai_agent_output_mode", "prompted")

    async def lora_like(messages, info):
        return ModelResponse(
            parts=[
                TextPart(
                    '{"category": "AI Tools", "max_monthly_budget": 20, '
                    '"must_have_open_source": true, "preferred_tech_stack": ["python"], '
                    '"required_features": ["SSO"], "notes": ""}'
                )
            ]
        )

    advisor = RequirementAdvisor(FunctionModel(lora_like), circuit=_fresh_circuit())
    result = await advisor.advise("need an AI tool under $20", {}, "trace")

    assert isinstance(result, RequirementRefinement)
    assert result.category.value == "AI Tools"
    assert result.max_monthly_budget == 20
    assert result.required_features == ["SSO"]
