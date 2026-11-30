"""LangGraph execution: routing, skipping, retries, termination, checkpointing."""
import asyncio

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

from src.agents.graph import WorkflowServices
from src.agents.orchestrator import AgenticWorkflowOrchestrator
from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.api.app import app
from src.config import settings
from src.data.loader import catalog
from src.mcp.server import mcp_server
from src.models.query import UserQuery
from src.models.recommendation import RecommendationItem


class RecordingAgent:
    """Stage stub that records calls and applies a small state mutation."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = 0

    async def process(self, state, **kwargs):
        self.calls += 1
        return await self.handler(state)


def _product():
    return catalog.get_all()[0].model_copy(deep=True)


def _item(product, rank=1):
    return RecommendationItem(
        product=product,
        rank=rank,
        score=90.0,
        semantic_similarity=0.9,
        feature_match_score=0.9,
        budget_fit_score=1.0,
        explanation="grounded",
    )


def _services(*, research_handler=None, retrieval_handler=None, ranking_handler=None, verifier=None):
    async def default_research(state):
        state.audit_notes.append("research called")
        return state

    async def default_retrieval(state):
        state.retrieved_candidates = [(_product(), 0.9)]
        state.audit_notes.append("retrieval called")
        return state

    async def default_ranking(state):
        state.ranked_items = [_item(product) for product, _ in state.retrieved_candidates]
        state.verification_passed = True
        return state

    class PassingVerifier:
        def __init__(self):
            self.calls = []

        async def process(self, state, *, strict=False):
            self.calls.append(strict)
            state.verification_passed = True
            return state

    return WorkflowServices(
        requirement_analyzer=RequirementAnalysisAgent(),
        web_researcher=RecordingAgent(research_handler or default_research),
        retrieval_agent=RecordingAgent(retrieval_handler or default_retrieval),
        ranking_agent=RecordingAgent(ranking_handler or default_ranking),
        verifier_agent=verifier or PassingVerifier(),
    )


def _orchestrator(services, *, checkpointer=None):
    return AgenticWorkflowOrchestrator(services=services, checkpointer=checkpointer)


@pytest.mark.asyncio
async def test_deterministic_route_skips_research_and_retrieval():
    services = _services()
    workflow = _orchestrator(services)

    response = await workflow.run_workflow(
        UserQuery(raw_query="show me pinecone-vector-db details", include_web_search=False)
    )

    assert response.deterministic is True
    assert services.web_researcher.calls == 0
    assert services.retrieval_agent.calls == 0
    assert response.items and response.items[0].product.id == "pinecone-vector-db"
    stages = [trace["stage"] for trace in response.guardrails["stage_trace"]]
    assert stages == ["requirements", "ranking", "verification", "finalize"]


@pytest.mark.asyncio
async def test_research_and_retrieval_run_when_reasoning_is_required():
    services = _services()
    workflow = _orchestrator(services)

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool for a small team", include_web_search=False)
    )

    assert response.deterministic is False
    assert services.web_researcher.calls == 1
    assert services.retrieval_agent.calls == 1
    assert response.retrieval_count == 1


@pytest.mark.asyncio
async def test_empty_candidates_terminate_without_ranking():
    services = _services(retrieval_handler=lambda state: _empty(state))
    workflow = _orchestrator(services)

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    assert response.items == []
    assert services.ranking_agent.calls == 0
    assert any("Early exit: no candidates" in note for note in response.guardrails["notes"])


async def _empty(state):
    state.retrieved_candidates = []
    return state


@pytest.mark.asyncio
async def test_failed_verification_retries_once_with_strict_rules_then_succeeds():
    class FlakyVerifier:
        def __init__(self):
            self.calls = []

        async def process(self, state, *, strict=False):
            self.calls.append(strict)
            for item in state.ranked_items:
                claim = "Missing or invalid official URL provenance."
                if claim not in item.uncertain_claims:
                    item.uncertain_claims.append(claim)
            state.verification_passed = len(self.calls) >= 2
            return state

    verifier = FlakyVerifier()
    workflow = _orchestrator(_services(verifier=verifier))

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    assert verifier.calls == [False, True]
    assert response.guardrails["verification_attempts"] == 2
    # The retry pass re-verified and passed; the recommendation is returned.
    assert response.items


@pytest.mark.asyncio
async def test_verification_retries_are_bounded(monkeypatch):
    class AlwaysFailingVerifier:
        def __init__(self):
            self.calls = []

        async def process(self, state, *, strict=False):
            self.calls.append(strict)
            for item in state.ranked_items:
                claim = "Missing or invalid official URL provenance."
                if claim not in item.uncertain_claims:
                    item.uncertain_claims.append(claim)
            state.verification_passed = False
            return state

    monkeypatch.setattr(settings, "agent_max_verification_retries", 2)
    verifier = AlwaysFailingVerifier()
    workflow = _orchestrator(_services(verifier=verifier))

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    assert verifier.calls == [False, True, True]
    assert response.guardrails["verification_attempts"] == 3
    assert response.items  # returned with explicit confidence/claims, not dropped silently


@pytest.mark.asyncio
async def test_stage_timeout_degrades_and_still_returns(monkeypatch):
    async def slow_ranking(state):
        await asyncio.sleep(2.0)
        return state

    monkeypatch.setattr(settings, "agent_step_timeout_seconds", 0.15)
    services = _services(ranking_handler=slow_ranking)
    workflow = _orchestrator(services)

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    ranking_trace = next(
        trace for trace in response.guardrails["stage_trace"] if trace["stage"] == "ranking"
    )
    assert ranking_trace["status"] == "timeout"
    assert any("ranking skipped" in note for note in response.guardrails["notes"])
    assert response.items == []


@pytest.mark.asyncio
async def test_invalid_stage_output_is_rejected_and_recovered():
    class BrokenRanking:
        async def process(self, state):
            return {"not": "an AgentState"}

    workflow = _orchestrator(_services(ranking_handler=None))
    workflow.services.ranking_agent = BrokenRanking()

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    ranking_trace = next(
        trace for trace in response.guardrails["stage_trace"] if trace["stage"] == "ranking"
    )
    assert ranking_trace["status"] == "error"
    assert response.items == []
    assert any("ranking failed" in note for note in response.guardrails["notes"])


@pytest.mark.asyncio
async def test_agent_exception_is_audited_and_workflow_continues():
    async def failing_ranking(state):
        raise RuntimeError("ranker exploded")

    workflow = _orchestrator(_services(ranking_handler=failing_ranking))
    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    assert any("ranker exploded" in note for note in response.guardrails["notes"])
    assert response.items == []
    assert response.guardrails["stage_trace"][-1]["stage"] == "finalize"


@pytest.mark.asyncio
async def test_workflow_state_is_preserved_between_nodes():
    workflow = _orchestrator(_services())

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    assert response.original_query == "best observability tool"
    assert response.parsed_intent["raw_text"] == "best observability tool"
    assert response.audit_trace_id
    assert response.parsed_intent["detected_category"]
    assert [trace["step"] for trace in response.guardrails["stage_trace"]] == [1, 2, 3, 4, 5, 6]


@pytest.mark.asyncio
async def test_langgraph_checkpoint_is_written_per_run():
    saver = MemorySaver()
    workflow = _orchestrator(_services(), checkpointer=saver)

    response = await workflow.run_workflow(
        UserQuery(raw_query="best observability tool", include_web_search=False)
    )

    snapshot = await workflow.graph.aget_state(
        {"configurable": {"thread_id": response.audit_trace_id}}
    )
    assert snapshot.values["agent_state"].trace_id == response.audit_trace_id
    assert snapshot.values["steps"] >= 3
    assert response.guardrails["checkpointer"] == "InMemorySaver"


def test_api_recommend_uses_the_langgraph_engine():
    client = TestClient(app)
    tokens = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "password",
            "username": "analyst@recommender.local",
            "password": "AnalystPass!2026",
        },
    ).json()

    response = client.post(
        "/api/recommend",
        json={
            "raw_query": "Need an open-source vector database for Python with metadata filtering",
            "top_k": 3,
            "include_web_search": False,
        },
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )

    assert response.status_code == 200, response.text
    data = response.json()
    assert data["guardrails"]["engine"] == "langgraph"
    assert "requirements" in data["guardrails"]["completed_stages"]
    assert data["items"]


@pytest.mark.asyncio
async def test_mcp_rank_tool_uses_the_langgraph_engine():
    response = await mcp_server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "rank_recommendations",
                "arguments": {
                    "prompt": "open source vector database with metadata filtering",
                },
            },
        }
    )
    assert response["result"]["isError"] is False
    payload = response["result"]["content"][0]["text"]
    assert '"engine": "langgraph"' in payload
    assert '"items"' in payload
