"""LangGraph execution engine for the recommendation workflow.

The graph replaces the hand-written stage sequence in the orchestrator. Each
node wraps exactly one existing agent/step, so the intelligence stays in the
agents and retrieval stack while orchestration becomes declarative:

    START -> requirements -> (research -> retrieval)? -> ranking -> verification?
              |                                                            |
              +--> ranking (deterministic lookup)                          |
              +--> finalize (no candidates)                                |
                                                                           v
                                                                      finalize -> END

Routing rules:

* **Research skip** — deterministic catalog lookups never reach web research;
  the research advisor can also declare the indexed catalog sufficient.
* **Retrieval skip** — only the existing deterministic router may skip hybrid
  retrieval, by supplying catalog candidates during requirement analysis.
* **Verification retry** — a failed verification pass is retried once per
  configured budget with stricter evidence rules; unsupported items are then
  removed instead of returned.
* **Safe termination** — empty candidates or an empty ranking go straight to
  finalize; unsupported recommendations (invalid provenance URL) are dropped.

All node failures/timeouts degrade to the current state with an audit note,
matching the previous orchestrator's behaviour. Per-run state (step count,
deadline, retry counter) lives in the graph state, never in globals.
"""
from __future__ import annotations

import asyncio
import logging
import operator
import time
from dataclasses import dataclass, field
from typing import Annotated, Any, Awaitable, Callable, Dict, List, Optional, Sequence, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from src.agents.state import AgentState
from src.agents.verifier_agent import HARD_EVIDENCE_MARKERS
from src.config import settings
from src.data.loader import catalog
from src.models.product import DigitalProduct
from src.optimization.deterministic import deterministic_router

logger = logging.getLogger(__name__)

StageProcess = Callable[..., Awaitable[AgentState]]


class WorkflowState(TypedDict, total=False):
    """Typed graph state: one workflow snapshot plus per-run orchestration data."""

    agent_state: AgentState
    verification_attempts: int
    max_verification_attempts: int
    verification_retryable: bool
    steps: int
    started_monotonic: float
    stage_trace: Annotated[List[Dict[str, Any]], operator.add]


@dataclass
class WorkflowServices:
    """Injected services; the graph never constructs agents or retriever itself."""

    requirement_analyzer: Any
    web_researcher: Any
    retrieval_agent: Any
    ranking_agent: Any
    verifier_agent: Any
    products_provider: Callable[[], Sequence[DigitalProduct]] = field(
        default=catalog.get_all
    )


def _remaining_seconds(state: WorkflowState) -> float:
    started = float(state.get("started_monotonic", time.monotonic()))
    return settings.agent_total_timeout_seconds - (time.monotonic() - started)


def _trace(
    stage: str,
    status: str,
    started: float,
    *,
    step: int,
    note: str = "",
) -> Dict[str, Any]:
    return {
        "stage": stage,
        "status": status,
        "step": step,
        "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 3),
        "note": note,
    }


async def _run_stage(
    state: WorkflowState,
    stage: str,
    process: StageProcess,
) -> Dict[str, Any]:
    """Run one stage under the step/total budgets and validate the result."""
    current = state["agent_state"].model_copy(deep=True)
    steps = int(state.get("steps", 0)) + 1
    started = time.perf_counter()

    remaining = _remaining_seconds(state)
    if steps > settings.agent_max_steps or remaining <= 0:
        note = (
            f"Guardrail: {stage} skipped: workflow budget exhausted "
            f"({steps}/{settings.agent_max_steps} steps, {remaining:.1f}s left)."
        )
        current.guardrail_notes.append(note)
        current.audit_notes.append(note)
        return {
            "agent_state": current,
            "steps": steps,
            "stage_trace": [_trace(stage, "skipped", started, step=steps, note=note)],
        }

    timeout = max(0.1, min(settings.agent_step_timeout_seconds, remaining))
    status = "ok"
    error_note = ""
    try:
        updated = await asyncio.wait_for(process(current), timeout=timeout)
        # Validate the typed contract between stages (products rehydrate as
        # DigitalProduct because the state model now types them explicitly).
        validated = AgentState.model_validate(updated.model_dump())
    except asyncio.TimeoutError:
        status = "timeout"
        error_note = f"Guardrail: {stage} skipped: exceeded {timeout:g}s."
        validated = current
    except Exception as exc:  # noqa: BLE001 - degrade to the current state
        status = "error"
        error_note = f"Guardrail: {stage} failed: {type(exc).__name__}: {exc}"
        logger.exception("Workflow stage %s failed: %s", stage, exc)
        validated = current

    if error_note:
        validated.guardrail_notes.append(error_note)
        validated.audit_notes.append(error_note)
        logger.warning(error_note)

    return {
        "agent_state": validated,
        "steps": steps,
        "stage_trace": [_trace(stage, status, started, step=steps, note=error_note)],
    }


def build_workflow_graph(services: WorkflowServices, *, checkpointer: Optional[BaseCheckpointSaver] = None):
    """Compile the LangGraph workflow. The graph is stateless between runs."""

    async def requirements_node(state: WorkflowState) -> Dict[str, Any]:
        result = await _run_stage(
            state, "requirements", services.requirement_analyzer.process
        )
        agent_state = result["agent_state"]
        plan = deterministic_router.plan(agent_state.query, services.products_provider())
        if plan.handled:
            agent_state.deterministic_path = True
            agent_state.deterministic_reason = plan.reason
            agent_state.retrieved_candidates = plan.candidates
            agent_state.audit_notes.append(f"DeterministicFirst: {plan.reason}")
        result["agent_state"] = agent_state
        return result

    async def research_node(state: WorkflowState) -> Dict[str, Any]:
        return await _run_stage(state, "web_research", services.web_researcher.process)

    async def retrieval_node(state: WorkflowState) -> Dict[str, Any]:
        return await _run_stage(state, "retrieval", services.retrieval_agent.process)

    async def ranking_node(state: WorkflowState) -> Dict[str, Any]:
        return await _run_stage(state, "ranking", services.ranking_agent.process)

    async def verification_node(state: WorkflowState) -> Dict[str, Any]:
        attempt = int(state.get("verification_attempts", 0))
        strict = attempt > 0

        async def process(current: AgentState) -> AgentState:
            return await services.verifier_agent.process(current, strict=strict)

        result = await _run_stage(state, "verification", process)
        result["verification_attempts"] = attempt + 1
        # A retry can only help when a claim is a hard evidence conflict that the
        # strict pass may remove. Soft claims (freshness notices, model reviews)
        # are reported, not retried forever.
        result["verification_retryable"] = any(
            marker in claim
            for item in result["agent_state"].ranked_items
            for claim in item.uncertain_claims
            for marker in HARD_EVIDENCE_MARKERS
        )
        return result

    async def finalize_node(state: WorkflowState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent_state = state["agent_state"].model_copy(deep=True)

        supported = [
            item
            for item in agent_state.ranked_items
            if (item.product.source_url or "").lower().startswith(("http://", "https://"))
        ]
        dropped = len(agent_state.ranked_items) - len(supported)
        if dropped:
            agent_state.ranked_items = supported
            for index, item in enumerate(supported, start=1):
                item.rank = index
            note = (
                f"Final guard: removed {dropped} recommendation(s) without a valid "
                "source URL."
            )
            agent_state.guardrail_notes.append(note)
            agent_state.audit_notes.append(note)

        notes = set(agent_state.guardrail_notes)
        if not agent_state.retrieved_candidates:
            message = "Early exit: no candidates survived retrieval."
            if message not in notes:
                agent_state.guardrail_notes.append(message)
                agent_state.audit_notes.append(message)
        elif not agent_state.ranked_items:
            message = "Early exit: ranking produced no items; verification skipped."
            if message not in notes:
                agent_state.guardrail_notes.append(message)
                agent_state.audit_notes.append(message)

        return {
            "agent_state": agent_state,
            "stage_trace": [
                _trace("finalize", "ok", started, step=int(state.get("steps", 0)) + 1)
            ],
        }

    def after_requirements(state: WorkflowState) -> str:
        agent_state = state["agent_state"]
        if agent_state.deterministic_path:
            return "ranking" if agent_state.retrieved_candidates else "finalize"
        return "research"

    def after_retrieval(state: WorkflowState) -> str:
        return "ranking" if state["agent_state"].retrieved_candidates else "finalize"

    def after_ranking(state: WorkflowState) -> str:
        return "verification" if state["agent_state"].ranked_items else "finalize"

    def after_verification(state: WorkflowState) -> str:
        if state["agent_state"].verification_passed:
            return "finalize"
        attempts = int(state.get("verification_attempts", 0))
        limit = int(state.get("max_verification_attempts", 0))
        retryable = bool(state.get("verification_retryable", False))
        return "verification" if retryable and attempts < limit else "finalize"

    graph = StateGraph(WorkflowState)
    graph.add_node("requirements", requirements_node)
    graph.add_node("research", research_node)
    graph.add_node("retrieval", retrieval_node)
    graph.add_node("ranking", ranking_node)
    graph.add_node("verification", verification_node)
    graph.add_node("finalize", finalize_node)

    graph.add_edge(START, "requirements")
    graph.add_conditional_edges(
        "requirements",
        after_requirements,
        {"research": "research", "ranking": "ranking", "finalize": "finalize"},
    )
    graph.add_edge("research", "retrieval")
    graph.add_conditional_edges(
        "retrieval",
        after_retrieval,
        {"ranking": "ranking", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "ranking",
        after_ranking,
        {"verification": "verification", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "verification",
        after_verification,
        {"verification": "verification", "finalize": "finalize"},
    )
    graph.add_edge("finalize", END)
    return graph.compile(checkpointer=checkpointer)
