"""LangGraph-backed orchestrator for the recommendation workflow.

``AgenticWorkflowOrchestrator`` keeps its public API (constructor, ``run_workflow``,
``refresh_retriever``) but no longer sequences agents by hand. It compiles a
LangGraph state graph once and invokes it per request; response caching, guard
summaries, audit events, and the ``RecommendationResponse`` contract are
preserved. The synchronous cache lookup still happens before the graph starts,
so identical requests never pay for orchestration.
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any, Dict, Optional

from langgraph.checkpoint.memory import MemorySaver

from src.agents.graph import WorkflowServices, WorkflowState, build_workflow_graph
from src.agents.ranking_agent import RankingAgent
from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.retrieval_agent import RetrievalAgent
from src.agents.state import AgentState
from src.agents.verifier_agent import EvidenceVerificationAgent
from src.agents.web_researcher import WebResearchAgent
from src.config import settings
from src.models.query import UserQuery
from src.models.recommendation import RecommendationResponse
from src.optimization.cache import clear_pipeline_caches, make_cache_key, response_cache
from src.retrieval.hybrid_retriever import HybridRetriever
from src.telemetry.otel_audit import audit_logger, trace_agent_execution

logger = logging.getLogger(__name__)


class AgenticWorkflowOrchestrator:
    """Runs the LangGraph workflow over the existing agents and retrieval stack."""

    def __init__(
        self,
        hybrid_retriever: Optional[HybridRetriever] = None,
        *,
        services: Optional[WorkflowServices] = None,
        checkpointer: Any = None,
    ):
        self.retriever = hybrid_retriever
        if services is None:
            self.retriever = hybrid_retriever or HybridRetriever()
            services = WorkflowServices(
                requirement_analyzer=RequirementAnalysisAgent(),
                web_researcher=WebResearchAgent(),
                retrieval_agent=RetrievalAgent(self.retriever),
                ranking_agent=RankingAgent(),
                verifier_agent=EvidenceVerificationAgent(),
            )
        self.services = services

        if checkpointer is None and settings.langgraph_checkpointing:
            checkpointer = MemorySaver()
        self.checkpointer = checkpointer
        self.graph = build_workflow_graph(self.services, checkpointer=checkpointer)

    def refresh_retriever(self) -> None:
        """Re-index the catalog after ingestion so new products are searchable."""
        if self.retriever is not None:
            self.retriever.reload()
        # Layer 6: catalog changes invalidate response/retrieval/tool caches.
        clear_pipeline_caches()

    def _cache_key(self, query: UserQuery, allow_url_fetch: bool) -> str:
        return make_cache_key(
            "workflow-response",
            query.model_dump(mode="json"),
            allow_url_fetch,
        )

    @trace_agent_execution(agent_name="Orchestrator", event_type="execute_workflow")
    async def run_workflow(
        self, query: UserQuery, *, allow_url_fetch: bool = False
    ) -> RecommendationResponse:
        """Run the compiled LangGraph workflow for one request."""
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

        initial_state: WorkflowState = {
            "agent_state": AgentState(
                trace_id=trace_id,
                query=query_snapshot,
                url_fetch_allowed=allow_url_fetch,
            ),
            "verification_attempts": 0,
            # The configured value is a retry budget; the first pass is always allowed.
            "max_verification_attempts": max(0, settings.agent_max_verification_retries) + 1,
            "steps": 0,
            "started_monotonic": time.monotonic(),
        }
        config = {
            "configurable": {"thread_id": trace_id},
            "recursion_limit": max(10, settings.agent_max_steps * 3),
        }

        final: Optional[WorkflowState] = None
        failure_note = ""
        try:
            final = await asyncio.wait_for(
                self.graph.ainvoke(initial_state, config),
                timeout=settings.agent_total_timeout_seconds
                + settings.agent_step_timeout_seconds,
            )
        except asyncio.TimeoutError:
            failure_note = (
                "Guardrail: workflow graph exceeded the total deadline; "
                "returning the safest available result."
            )
            logger.warning(failure_note)
        except Exception as exc:  # noqa: BLE001 - API must still answer safely
            failure_note = f"Guardrail: workflow graph failed: {type(exc).__name__}: {exc}"
            logger.exception("LangGraph workflow failed")

        if final is not None:
            state = final["agent_state"]
            stage_trace: list[Dict[str, Any]] = list(final.get("stage_trace", []))
            steps = int(final.get("steps", 0))
            verification_attempts = int(final.get("verification_attempts", 0))
        else:
            state = AgentState(
                trace_id=trace_id,
                query=query_snapshot,
                url_fetch_allowed=allow_url_fetch,
            )
            state.guardrail_notes.append(failure_note)
            state.audit_notes.append(failure_note)
            stage_trace = []
            steps = 0
            verification_attempts = 0

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0
        state.execution_time_ms = round(elapsed_ms, 2)

        audit_logger.record_event(
            event_type="workflow_completed",
            agent_name="Orchestrator",
            payload={
                "trace_id": trace_id,
                "query": query.raw_query,
                "engine": "langgraph",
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

        guardrails: Dict[str, Any] = {
            "engine": "langgraph",
            "checkpointer": type(self.checkpointer).__name__ if self.checkpointer else "none",
            "steps": steps,
            "max_steps": settings.agent_max_steps,
            "verification_attempts": verification_attempts,
            "completed_stages": [
                str(trace.get("stage")) for trace in stage_trace if trace.get("status") == "ok"
            ],
            "stage_trace": stage_trace,
            "notes": list(state.guardrail_notes),
        }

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
            guardrails=guardrails,
        )
        response_cache.set(cache_key, response.model_dump(mode="json"))
        return response


orchestrator = AgenticWorkflowOrchestrator()
