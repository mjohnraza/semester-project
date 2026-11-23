"""Tests for multi-agent collective and workflow orchestrator."""
import pytest
from src.models.query import UserQuery
from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.state import AgentState
from src.agents.orchestrator import orchestrator


@pytest.mark.asyncio
async def test_requirement_analyzer():
    agent = RequirementAnalysisAgent()
    query = UserQuery(raw_query="Need an open source vector database for Python with $0 budget")
    state = AgentState(trace_id="test-trace-1", query=query)
    
    updated_state = await agent.process(state)
    assert updated_state.parsed_intent["detected_category"] == "Vector Databases"
    assert updated_state.parsed_intent["max_budget_usd"] == 0.0
    assert updated_state.parsed_intent["must_be_open_source"] is True
    assert "python" in updated_state.parsed_intent["tech_stack"]


@pytest.mark.asyncio
async def test_orchestrator_workflow():
    query = UserQuery(raw_query="Best browser automation tool for testing", top_k=3)
    response = await orchestrator.run_workflow(query)
    
    assert response.query_id.startswith("qry_")
    assert len(response.items) > 0
    assert response.execution_time_ms > 0
    assert response.audit_trace_id is not None
    assert response.items[0].product.name is not None
    assert response.items[0].explanation != ""
