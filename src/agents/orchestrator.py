"""Agentic workflow orchestrator executing multi-agent graph."""
import time
import uuid
from typing import Optional
from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.web_researcher import WebResearchAgent
from src.agents.retrieval_agent import RetrievalAgent
from src.agents.ranking_agent import RankingAgent
from src.agents.verifier_agent import EvidenceVerificationAgent
from src.agents.state import AgentState
from src.retrieval.hybrid_retriever import HybridRetriever
from src.models.query import UserQuery
from src.models.recommendation import RecommendationResponse
from src.telemetry.otel_audit import audit_logger, trace_agent_execution


class AgenticWorkflowOrchestrator:
    """Coordinates requirement analysis, research, retrieval, ranking, and verification."""

    def __init__(self, hybrid_retriever: Optional[HybridRetriever] = None):
        self.retriever = hybrid_retriever or HybridRetriever()
        self.requirement_analyzer = RequirementAnalysisAgent()
        self.web_researcher = WebResearchAgent()
        self.retrieval_agent = RetrievalAgent(self.retriever)
        self.ranking_agent = RankingAgent()
        self.verifier_agent = EvidenceVerificationAgent()

    @trace_agent_execution(agent_name="Orchestrator", event_type="execute_workflow")
    def refresh_retriever(self) -> None:
        """Re-index the catalog after ingestion so new products are searchable."""
        self.retriever.reload()

    async def run_workflow(
        self, query: UserQuery, *, allow_url_fetch: bool = False
    ) -> RecommendationResponse:
        """Run the complete asynchronous multi-agent pipeline."""
        start_time = time.perf_counter()
        trace_id = uuid.uuid4().hex

        # Initial state
        state = AgentState(trace_id=trace_id, query=query, url_fetch_allowed=allow_url_fetch)

        # Stage 1: Requirement Analysis
        state = await self.requirement_analyzer.process(state)

        # Stage 2: Web Research
        state = await self.web_researcher.process(state)

        # Stage 3: Retrieval Agent (BM25 + Semantic Vector)
        state = await self.retrieval_agent.process(state)

        # Stage 4: Ranking & Recommendation Agent
        state = await self.ranking_agent.process(state)

        # Stage 5: Evidence Verification Agent
        state = await self.verifier_agent.process(state)

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        state.execution_time_ms = round(elapsed_ms, 2)

        # Audit final completion
        audit_logger.record_event(
            event_type="workflow_completed",
            agent_name="Orchestrator",
            payload={
                "trace_id": trace_id,
                "query": query.raw_query,
                "retrieved_count": len(state.retrieved_candidates),
                "ranked_count": len(state.ranked_items),
                "verification_passed": state.verification_passed,
            },
            trace_id=trace_id,
            latency_ms=state.execution_time_ms,
        )

        return RecommendationResponse(
            query_id=f"qry_{uuid.uuid4().hex[:8]}",
            original_query=query.raw_query,
            parsed_intent=state.parsed_intent,
            items=state.ranked_items,
            retrieval_count=len(state.retrieved_candidates),
            execution_time_ms=state.execution_time_ms,
            model_adapter_used=state.model_adapter_used,
            audit_trace_id=trace_id,
        )


orchestrator = AgenticWorkflowOrchestrator()
