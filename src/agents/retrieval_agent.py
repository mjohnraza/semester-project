"""Retrieval Agent integrating Hybrid BM25 and Semantic Vector search."""
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.retrieval.hybrid_retriever import HybridRetriever
from src.telemetry.otel_audit import trace_agent_execution


class RetrievalAgent(BaseAgent):
    """Executes hybrid retrieval over the indexed digital product repository."""

    def __init__(self, hybrid_retriever: HybridRetriever):
        super().__init__(name="RetrievalAgent", role="Hybrid RAG search and candidate scoring")
        self.retriever = hybrid_retriever

    @trace_agent_execution(agent_name="RetrievalAgent", event_type="execute_retrieval")
    async def process(self, state: AgentState) -> AgentState:
        candidates = await self.retriever.retrieve(state.query, candidate_pool_size=15)
        state.retrieved_candidates = candidates
        state.audit_notes.append(f"RetrievalAgent retrieved {len(candidates)} candidate products.")
        return state
