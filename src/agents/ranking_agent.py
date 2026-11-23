"""Ranking and Recommendation Agent with multi-factor scoring."""
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.recommendation.engine import RecommendationEngine
from src.telemetry.otel_audit import trace_agent_execution


class RankingAgent(BaseAgent):
    """Applies multi-factor scoring and synthesizes grounded explanations."""

    def __init__(self):
        super().__init__(name="RankingAgent", role="Multi-factor ranking and grounded explanations")
        self.engine = RecommendationEngine()

    @trace_agent_execution(agent_name="RankingAgent", event_type="rank_products")
    async def process(self, state: AgentState) -> AgentState:
        ranked_items = self.engine.process_recommendations(
            scored_candidates=state.retrieved_candidates,
            query=state.query,
        )
        state.ranked_items = ranked_items
        state.audit_notes.append(f"RankingAgent produced {len(ranked_items)} ranked recommendations.")
        return state
