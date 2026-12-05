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

from src.agents.ai_runtime import (
    bind_usage_sink,
    release_usage_sink,
    token_cost_usd,
)
from src.agents.graph import WorkflowServices, WorkflowState, build_workflow_graph
from src.agents.persistence import WorkflowStore, build_checkpointer
from src.agents.ranking_agent import RankingAgent
from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.retrieval_agent import RetrievalAgent
from src.agents.state import AgentState
from src.agents.verifier_agent import EvidenceVerificationAgent
from src.agents.web_researcher import WebResearchAgent
from src.config import settings
from src.evidence.ledger import EvidenceLedger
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
            checkpointer = build_checkpointer(settings.langgraph_checkpoint_db)
        self.checkpointer = checkpointer
        self.store = WorkflowStore(settings.langgraph_checkpoint_db)
        self.evidence_ledger = EvidenceLedger(settings.evidence_ledger_db)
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
        self, query: UserQuery, *, allow_url_fetch: bool = False, on_stage=None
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
        usage_sink: Dict[str, int] = {}
        usage_token = bind_usage_sink(usage_sink)
        try:
            accumulated: Dict[str, Any] = {k: (v if not isinstance(v, dict) else dict(v)) for k, v in initial_state.items()}
            async def _stream() -> None:
                nonlocal accumulated
                async for chunk in self.graph.astream(initial_state, config, stream_mode="updates"):
                    for node, update in (chunk or {}).items():
                        if node == "__end__":
                            continue
                        if on_stage is not None:
                            try:
                                await on_stage({"stage": str(node), "status": "ok"})
                            except Exception:  # noqa: BLE001
                                pass
                        if isinstance(update, dict):
                            for key, value in update.items():
                                if key == "stage_trace" and isinstance(value, list):
                                    accumulated[key] = list(accumulated.get(key) or []) + list(value)
                                elif isinstance(value, dict) and isinstance(accumulated.get(key), dict) and key != "agent_state":
                                    accumulated[key] = {**accumulated.get(key, {}), **value}
                                else:
                                    accumulated[key] = value
            await asyncio.wait_for(
                _stream(),
                timeout=settings.agent_total_timeout_seconds
                + settings.agent_step_timeout_seconds,
            )
            final = accumulated  # type: ignore[assignment]
        except asyncio.TimeoutError:
            failure_note = (
                "Guardrail: workflow graph exceeded the total deadline; "
                "returning the safest available result."
            )
            logger.warning(failure_note)
        except Exception as exc:  # noqa: BLE001 - API must still answer safely
            failure_note = f"Guardrail: workflow graph failed: {type(exc).__name__}: {exc}"
            logger.exception("LangGraph workflow failed")
        finally:
            release_usage_sink(usage_token)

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

        state.llm_usage = dict(usage_sink)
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
            "llm_usage": dict(state.llm_usage),
            "llm_cost_usd": token_cost_usd(state.llm_usage),
            "token_budget": settings.ai_agent_token_budget,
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
        try:
            self.evidence_ledger.record_response(trace_id, response.items)
        except Exception:  # noqa: BLE001 - audit enrichment must not fail a response
            logger.exception("Evidence ledger write failed")
        response_cache.set(cache_key, response.model_dump(mode="json"))
        self.store.save_run(
            trace_id, query.raw_query, response.model_dump(mode="json")
        )
        return response

    async def resume_workflow(self, trace_id: str) -> Optional[RecommendationResponse]:
        """Continue a persisted thread, or return the stored result if it finished."""
        stored = self.store.get_run(trace_id)
        if stored and stored.get("response"):
            return RecommendationResponse.model_validate(stored["response"])
        config = {
            "configurable": {"thread_id": trace_id},
            "recursion_limit": max(10, settings.agent_max_steps * 3),
        }
        snapshot = await self.graph.aget_state(config)
        if not snapshot.values:
            return None
        final = await self.graph.ainvoke(None, config)
        state = final["agent_state"]
        response = RecommendationResponse(
            query_id=f"qry_{uuid.uuid4().hex[:8]}",
            original_query=state.query.raw_query,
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
            guardrails={
                "engine": "langgraph",
                "checkpointer": type(self.checkpointer).__name__ if self.checkpointer else "none",
                "resumed": True,
                "llm_usage": dict(state.llm_usage),
                "notes": list(state.guardrail_notes),
            },
        )
        self.store.save_run(
            trace_id,
            state.query.raw_query,
            response.model_dump(mode="json"),
            status="resumed",
        )
        return response

    # ------------------------------------------- agent-to-agent protocol (A2A)
    # The orchestrator is the single state owner for the workflow. LangGraph
    # handles the deterministic DAG (requirements / research / retrieval /
    # ranking / verification / finalize); PydanticAI (Google ADK) handles the
    # structured LLM reasoning (requirement refinement, research planning,
    # ranking narrative, evidence review). This method brokers the handoff:
    # a LangGraph node calls ``agent_handoff`` to ask the orchestrator to run an
    # ADK advisor, then the orchestrator resumes the graph with the returned
    # output injected back into ``agent_state``.

    async def handoff_to_adk(self, trace_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Run a PydanticAI ADK advisor against a workflow snapshot and return its result."

        The orchestrator is the only code that calls the ADK advisors directly;
        no agent is reachable from outside the process. The advisor is read-only
        with respect to workflow state: the orchestrator merges its output back
        into ``agent_state`` after the call.
        """
        from src.agents.ai_runtime import (
            EvidenceAdvisor,
            RankingAdvisor,
            RequirementAdvisor,
            ResearchAdvisor,
        )

        # Map a friendly target name to the advisor class.
        advisor_map = {
            "requirement-advisor": RequirementAdvisor(),
            "research-advisor": ResearchAdvisor(),
            "ranking-advisor": RankingAdvisor(),
            "evidence-advisor": EvidenceAdvisor(),
        }
        advisor_name = str(payload.get("advisor") or "requirement-advisor")
        advisor = advisor_map.get(advisor_name)
        if advisor is None:
            return {"error": f"Unknown advisor '{advisor_name}'. Choose from {list(advisor_map)}."}

        # Rebuild the workflow snapshot from the persisted run.
        state = AgentState(
            trace_id=trace_id,
            query=UserQuery(raw_query="resumed"),
            parsed_intent=payload.get("parsed_intent", {}),
            ranked_items=payload.get("ranked_items", []),
            retrieved_candidates=payload.get("retrieved_candidates", []),
        )

        # Compile the deterministic prompt for the advisor.
        prompt = await advisor.build_prompt(state)

        # Run the ADK agent in-process. This is a local call, not a network hop
        # to Google; the PydanticAI SDK is the ADK runtime here.
        try:
            output = await advisor.run(prompt, advisor.deps(state))
        except Exception as exc:
            return {
                "trace_id": trace_id,
                "advisor": advisor_name,
                "ok": False,
                "error": f"ADK advisor {advisor_name} failed: {exc}",
            }

        return {
            "trace_id": trace_id,
            "advisor": advisor_name,
            "ok": True,
            "output": output.model_dump(mode="json") if output else None,
            "note": (
                "ADK advisor result. The orchestrator resumes LangGraph with this "
                "as the next stage output; the graph may loop back to ranking or "
                "verification."
            ),
        }


orchestrator = AgenticWorkflowOrchestrator()
