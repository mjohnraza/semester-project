"""Agentic workflow orchestrator executing the guarded multi-agent graph."""
import time
import uuid
from typing import Optional

from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.web_researcher import WebResearchAgent
from src.agents.retrieval_agent import RetrievalAgent
from src.agents.ranking_agent import RankingAgent
from src.agents.verifier_agent import EvidenceVerificationAgent
from src.agents.state import AgentState
from src.data.loader import catalog
from src.optimization.cache import clear_pipeline_caches, make_cache_key, response_cache
from src.optimization.context import context_engineer
from src.optimization.deterministic import deterministic_router
from src.optimization.guardrails import WorkflowGuard, WorkflowLimitExceeded, WorkflowTimeout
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

    def refresh_retriever(self) -> None:
        """Re-index the catalog after ingestion so new products are searchable."""
        self.retriever.reload()
        # Layer 6: catalog changes invalidate response/retrieval/tool caches.
        clear_pipeline_caches()

    def _cache_key(self, query: UserQuery, allow_url_fetch: bool) -> str:
        return make_cache_key(
            "workflow-response",
            query.model_dump(mode="json"),
            allow_url_fetch,
        )

    async def _run_stage(
        self,
        guard: WorkflowGuard,
        state: AgentState,
        stage: str,
        agent,
    ) -> AgentState:
        """Run one agent under the workflow guard, degrading to current state."""
        try:
            return await guard.run(stage, lambda: agent.process(state))
        except (WorkflowTimeout, WorkflowLimitExceeded) as exc:
            message = f"Guardrail: {stage} skipped: {exc}"
            state.guardrail_notes.append(message)
            state.audit_notes.append(message)
            return state

    @trace_agent_execution(agent_name="Orchestrator", event_type="execute_workflow")
    async def run_workflow(
        self, query: UserQuery, *, allow_url_fetch: bool = False
    ) -> RecommendationResponse:
        """Run the complete asynchronous multi-agent pipeline."""
        start_time = time.perf_counter()
        trace_id = uuid.uuid4().hex

        # Snapshot the caller's query: requirement analysis enriches the working
        # copy, and the cache key must stay stable for the original request.
        query_snapshot = query.model_copy(deep=True)

        # Layer 6: identical requests reuse the measured response for a short TTL.
        cache_key = self._cache_key(query_snapshot, allow_url_fetch)
        cached = response_cache.get(cache_key)
        if cached is not None:
            response = RecommendationResponse.model_validate(cached)
            response.query_id = f"qry_{uuid.uuid4().hex[:8]}"
            response.audit_trace_id = trace_id
            response.execution_time_ms = 0.0
            response.cache_hit = True
            audit_logger.record_event(
                event_type="workflow_cache_hit",
                agent_name="Orchestrator",
                payload={"trace_id": trace_id, "query": query.raw_query},
                trace_id=trace_id,
                latency_ms=0.0,
            )
            return response

        guard = WorkflowGuard()
        state = AgentState(
            trace_id=trace_id, query=query_snapshot, url_fetch_allowed=allow_url_fetch
        )

        # Stage 1: Requirement Analysis
        state = await self._run_stage(guard, state, "requirements", self.requirement_analyzer)

        # Layer 1: answer structured lookups/filters without research or a model.
        plan = deterministic_router.plan(state.query, catalog.get_all())
        if plan.handled:
            state.deterministic_path = True
            state.deterministic_reason = plan.reason
            state.retrieved_candidates = plan.candidates
            state.audit_notes.append(f"DeterministicFirst: {plan.reason}")
        else:
            # Stage 2: Web Research
            state = await self._run_stage(guard, state, "web_research", self.web_researcher)

            # Stage 3: Retrieval Agent (BM25 + Semantic Vector)
            state = await self._run_stage(guard, state, "retrieval", self.retrieval_agent)

        # Layer 3: carry only the previous stage's useful context forward.
        state = context_engineer.compact(state)

        if not state.retrieved_candidates:
            # Layer 7: confidence-based early exit; nothing to rank or verify.
            message = "Early exit: no candidates survived retrieval."
            state.guardrail_notes.append(message)
            state.audit_notes.append(message)
        else:
            # Stage 4: Ranking & Recommendation Agent
            state = await self._run_stage(guard, state, "ranking", self.ranking_agent)

            # Stage 5: Evidence Verification Agent
            if state.ranked_items:
                state = await self._run_stage(guard, state, "verification", self.verifier_agent)
            else:
                state.guardrail_notes.append(
                    "Early exit: ranking produced no items; verification skipped."
                )
                state.audit_notes.append(
                    "Early exit: ranking produced no items; verification skipped."
                )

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
                "deterministic": state.deterministic_path,
                "model_tier": state.model_tier,
                "cache_hit": False,
            },
            trace_id=trace_id,
            latency_ms=state.execution_time_ms,
        )

        response = RecommendationResponse(
            query_id=f"qry_{uuid.uuid4().hex[:8]}",
            original_query=query.raw_query,
            parsed_intent=state.parsed_intent,
            items=state.ranked_items,
            retrieval_count=len(state.retrieved_candidates),
            execution_time_ms=state.execution_time_ms,
            model_adapter_used=state.model_adapter_used,
            audit_trace_id=trace_id,
            deterministic=state.deterministic_path,
            cache_hit=False,
            model_tier=state.model_tier,
            model_routing_reason=state.model_routing_reason,
            guardrails={**guard.summary(), "notes": state.guardrail_notes},
        )
        response_cache.set(cache_key, response.model_dump(mode="json"))
        return response


orchestrator = AgenticWorkflowOrchestrator()
