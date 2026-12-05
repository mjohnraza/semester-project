"""Central PydanticAI model/provider configuration and structured-output advisors.

Design rules:

* The provider is configured once here, from ``src.config.settings``. Agents do
  not construct HTTP clients or read model names themselves.
* The default provider is the existing vLLM OpenAI-compatible endpoint
  (``VLLM_BASE_URL``/``VLLM_MODEL``), which also serves the LoRA adapter.
  ``AI_AGENT_MODEL`` overrides the served model alias.
* Every advisor returns a typed Pydantic model or ``None``. It never fabricates
  a result: provider errors, timeouts, and validation failures degrade to
  ``None`` and are reported in the workflow audit notes.
* A small circuit breaker stops a dead provider from being called once per
  stage: after a failure, advisors are skipped for a cooldown window.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Optional, TypeVar
from urllib.parse import urlparse

import httpx
from openai import AsyncOpenAI
from contextvars import ContextVar

from pydantic_ai import Agent, NativeOutput, PromptedOutput, ToolOutput
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.settings import ModelSettings

from src.optimization.cache import make_cache_key, tool_cache

from src.agents.contracts import (
    AgentDependencies,
    EvidenceReview,
    RankingNarrative,
    RequirementRefinement,
    ResearchPlan,
)
from src.config import settings

logger = logging.getLogger(__name__)

OutputT = TypeVar("OutputT")


class ProviderCircuitBreaker:
    """Skip model calls for a cooldown window after a provider failure."""

    def __init__(self, cooldown_seconds: Optional[float] = None) -> None:
        self.cooldown_seconds = (
            settings.ai_agent_failure_cooldown_seconds
            if cooldown_seconds is None
            else cooldown_seconds
        )
        self._open_until = 0.0

    def allow(self) -> bool:
        return time.monotonic() >= self._open_until

    def trip(self) -> None:
        self._open_until = time.monotonic() + max(0.0, self.cooldown_seconds)

    def reset(self) -> None:
        self._open_until = 0.0


shared_circuit = ProviderCircuitBreaker()


async def provider_reachable() -> bool:
    """Fast TCP probe; avoids a full HTTP timeout for an absent Puter endpoint."""
    base_url = (settings.puter_base_url or "").strip()
    if not base_url:
        return False
    parsed = urlparse(base_url if "//" in base_url else f"//{base_url}")
    host = parsed.hostname
    if not host:
        return True  # unknown shape: let the model call report the real error
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port),
            timeout=max(0.05, settings.ai_agent_probe_timeout_seconds),
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:  # noqa: BLE001 - best effort close
            pass
        return True
    except (OSError, asyncio.TimeoutError):
        return False


UsageSink = Dict[str, int]
_current_usage: ContextVar[Optional[UsageSink]] = ContextVar("advisor_usage", default=None)
_CUMULATIVE_USAGE: Dict[str, int] = {
    "input_tokens": 0,
    "output_tokens": 0,
    "total_tokens": 0,
    "requests": 0,
    "cached_requests": 0,
}


def bind_usage_sink(sink: UsageSink):
    """Bind a per-workflow usage accumulator for the current async context."""
    return _current_usage.set(sink)


def release_usage_sink(token) -> None:
    _current_usage.reset(token)


def _record_usage(usage: Any, *, cached: bool = False) -> None:
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)

    _CUMULATIVE_USAGE["input_tokens"] += input_tokens
    _CUMULATIVE_USAGE["output_tokens"] += output_tokens
    _CUMULATIVE_USAGE["total_tokens"] += input_tokens + output_tokens
    _CUMULATIVE_USAGE["requests"] += 0 if cached else 1
    if cached:
        _CUMULATIVE_USAGE["cached_requests"] += 1

    sink = _current_usage.get()
    if sink is None:
        return
    sink["input_tokens"] = sink.get("input_tokens", 0) + input_tokens
    sink["output_tokens"] = sink.get("output_tokens", 0) + output_tokens
    sink["total_tokens"] = sink.get("total_tokens", 0) + input_tokens + output_tokens
    sink["requests"] = sink.get("requests", 0) + (0 if cached else 1)
    if cached:
        sink["cached_requests"] = sink.get("cached_requests", 0) + 1


def get_usage_summary() -> Dict[str, Any]:
    """Return cumulative LLM/agent token, request, and cost telemetry."""
    snapshot = dict(_CUMULATIVE_USAGE)
    return {
        **snapshot,
        "estimated_cost_usd": token_cost_usd(snapshot),
        "token_budget_per_run": int(settings.ai_agent_token_budget),
        "input_cost_per_1k_usd": float(settings.ai_agent_input_cost_per_1k),
        "output_cost_per_1k_usd": float(settings.ai_agent_output_cost_per_1k),
        "ai_agent_enabled": bool(settings.ai_agent_enabled),
    }


def token_budget_exhausted() -> bool:
    sink = _current_usage.get()
    budget = int(settings.ai_agent_token_budget)
    return bool(budget > 0 and sink is not None and sink.get("total_tokens", 0) >= budget)


def token_cost_usd(usage: Dict[str, int]) -> float:
    return round(
        usage.get("input_tokens", 0) / 1000.0 * settings.ai_agent_input_cost_per_1k
        + usage.get("output_tokens", 0) / 1000.0 * settings.ai_agent_output_cost_per_1k,
        6,
    )


def resolve_output_spec(model: type):
    """Map ``AI_AGENT_OUTPUT_MODE`` to a PydanticAI output specification.

    ``prompted`` is the default because a fine-tuned LoRA served by plain
    ``vllm serve`` may not have a tool-call parser or response_format support.
    """
    mode = (settings.ai_agent_output_mode or "prompted").strip().lower()
    if mode == "tool":
        return ToolOutput(model)
    if mode == "native":
        return NativeOutput(model)
    if mode != "prompted":
        logger.warning(
            "Unknown AI_AGENT_OUTPUT_MODE %r; using prompted output.", settings.ai_agent_output_mode
        )
    return PromptedOutput(model)


def build_default_model() -> Optional[Model]:
    """Build the configured Puter/OpenAI-compatible model, or ``None`` when off."""
    if not settings.ai_agent_enabled:
        return None
    base_url = (settings.puter_base_url or "").strip()
    if not base_url:
        return None
    # No hidden SDK retries: an unreachable vLLM must fail fast and trip the
    # circuit breaker instead of adding seconds to every request.
    http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(
            settings.ai_agent_timeout_seconds,
            connect=settings.ai_agent_connect_timeout_seconds,
        )
    )
    client = AsyncOpenAI(
        base_url=base_url,
        api_key=settings.puter_auth_token or "puter",
        max_retries=0,
        http_client=http_client,
    )
    return OpenAIChatModel(
        settings.ai_agent_model or settings.puter_model,
        provider=OpenAIProvider(openai_client=client),
    )


class StructuredAdvisor:
    """Base class: one PydanticAI agent, one typed output, optional model."""

    name = "advisor"
    instructions = "Return only the requested structured data. Never invent facts."
    output_type: type = RequirementRefinement

    def __init__(
        self,
        model: Optional[Model] = None,
        *,
        timeout_seconds: Optional[float] = None,
        circuit: Optional[ProviderCircuitBreaker] = None,
    ) -> None:
        self._model = model
        self._agent: Optional[Agent] = None
        self._agent_checked = False
        self.timeout_seconds = (
            settings.ai_agent_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        self.circuit = circuit or shared_circuit

    def _build_agent(self) -> Optional[Agent]:
        model = self._model if self._model is not None else build_default_model()
        if model is None:
            return None
        return Agent(
            model,
            output_type=resolve_output_spec(self.output_type),
            deps_type=AgentDependencies,
            instructions=self.instructions,
            retries=max(0, settings.ai_agent_max_retries),
            model_settings=ModelSettings(
                temperature=0,
                timeout=max(0.1, self.timeout_seconds),
            ),
            name=self.name,
        )

    def agent(self) -> Optional[Agent]:
        if not self._agent_checked:
            self._agent = self._build_agent()
            self._agent_checked = True
        return self._agent

    def deps(self, state: AgentState) -> AgentDependencies:
        """Inject a per-run :class:`AgentDependencies` from a workflow snapshot."""
        return AgentDependencies(trace_id=state.trace_id)

    async def build_prompt(self, state: AgentState) -> str:
        """Compose a deterministic prompt from a workflow snapshot for the ADK handoff."""
        lines: List[str] = []
        lines.append(f"trace_id: {state.trace_id}")
        lines.append(f"query: {state.query.raw_query}")
        lines.append(f"has_parsed_intent: {bool(state.parsed_intent)}")
        lines.append(f"retrieved_candidates: {len(state.retrieved_candidates)}")
        lines.append(f"ranked_items: {len(state.ranked_items)}")
        lines.append(f"verification_passed: {state.verification_passed}")
        lines.append(f"deterministic_path: {state.deterministic_path}")
        lines.append(f"model_adapter_used: {state.model_adapter_used}")
        lines.append(f"execution_time_ms: {state.execution_time_ms}")
        if state.guardrail_notes:
            lines.append("guardrail_notes:")
            for note in state.guardrail_notes:
                lines.append(f"  - {note}")
        if state.ranked_items:
            lines.append("ranked_items:")
            for item in state.ranked_items[:5]:
                lines.append(
                    f"  - {item.product.id}: {item.product.name} (score {item.score:.2f}, "
                    f"claims {len(item.uncertain_claims)}, proof {len(item.proof_links)})"
                )
        if state.retrieved_candidates:
            lines.append("retrieved_candidates:")
            for product, _ in state.retrieved_candidates[:10]:
                lines.append(f"  - {product.id}: {product.name}")
        return "\n".join(lines)

    async def run(self, prompt: str, deps: AgentDependencies) -> Optional[OutputT]:
        """Run once, returning validated output or ``None`` on any failure."""
        if not self.circuit.allow():
            return None
        if token_budget_exhausted():
            logger.warning("%s skipped: AI_AGENT_TOKEN_BUDGET exhausted.", self.name)
            return None
        # Only probe the configured provider; an injected test model is local.
        if self._model is None and not await provider_reachable():
            self.circuit.trip()
            logger.warning(
                "%s skipped: %s is not reachable.", self.name, settings.puter_base_url
            )
            return None
        agent = self.agent()
        if agent is None:
            return None
        cache_key = make_cache_key(
            "advisor",
            self.name,
            settings.ai_agent_model or settings.puter_model,
            self.output_type.__name__,
            prompt,
        )
        if settings.ai_agent_cache_enabled:
            cached = tool_cache.get(cache_key)
            if cached is not None:
                _record_usage(None, cached=True)
                return self.output_type.model_validate(cached)  # type: ignore[attr-defined]
        try:
            result = await asyncio.wait_for(
                agent.run(prompt, deps=deps),
                timeout=max(0.1, self.timeout_seconds),
            )
        except Exception as exc:  # noqa: BLE001 - provider failure must degrade, not crash
            self.circuit.trip()
            logger.warning("%s PydanticAI call failed: %s", self.name, exc)
            return None
        self.circuit.reset()
        usage = getattr(result, "usage", None)
        _record_usage(usage)
        if settings.ai_agent_cache_enabled:
            tool_cache.set(cache_key, result.output.model_dump(mode="json"))
        return result.output  # type: ignore[return-value]


class RequirementAdvisor(StructuredAdvisor):
    """Refines the deterministic requirement parse without overriding it."""

    name = "RequirementAdvisor"
    output_type = RequirementRefinement
    instructions = (
        "You extract product-shopping constraints for a digital-product catalog. "
        "Only report values the user actually stated. Do not invent a budget, a "
        "category, a licence requirement, or a mandatory feature. Use short canonical "
        "feature labels such as 'Metadata Filtering', 'Self-Hosted', 'SSO'. If a field "
        "is absent from the request, leave it null or empty."
    )

    async def advise(
        self, raw_query: str, parsed_intent: dict, trace_id: str
    ) -> Optional[RequirementRefinement]:
        prompt = (
            "User request:\n"
            f"{raw_query}\n\n"
            "Deterministic parse already found:\n"
            f"{parsed_intent}\n\n"
            "Refine only what is missing or clearly wrong. Return the structured object."
        )
        return await self.run(prompt, AgentDependencies(trace_id=trace_id))


class ResearchAdvisor(StructuredAdvisor):
    """Decides whether live research is worth a network call."""

    name = "ResearchAdvisor"
    output_type = ResearchPlan
    instructions = (
        "You decide whether a live web search would add information beyond an indexed "
        "product catalog. Recommend research only for fresh releases, pricing changes, "
        "or products likely absent from a curated catalog. Return at most two short, "
        "specific queries. Do not claim knowledge of current events."
    )

    async def advise(
        self,
        raw_query: str,
        catalog_size: int,
        include_web_search: bool,
        trace_id: str,
    ) -> Optional[ResearchPlan]:
        prompt = (
            f"User request:\n{raw_query}\n\n"
            f"Indexed catalog size: {catalog_size} products.\n"
            f"Caller allowed live search: {include_web_search}.\n"
            "Should live research run? Return the structured plan."
        )
        return await self.run(prompt, AgentDependencies(trace_id=trace_id))


class RankingAdvisor(StructuredAdvisor):
    """Adds grounded notes to already-ranked products; never reorders."""

    name = "RankingAdvisor"
    output_type = RankingNarrative
    instructions = (
        "You write one short, grounded note per product using only its provided record. "
        "Never invent features, prices, or ratings, and never propose an order. Only "
        "reference product ids that were supplied. If the record does not support a "
        "claim, omit the note."
    )

    async def advise(
        self,
        raw_query: str,
        candidates: list[dict],
        trace_id: str,
    ) -> Optional[RankingNarrative]:
        if not candidates:
            return None
        prompt = (
            f"User request:\n{raw_query}\n\n"
            "Ranked candidates (already ordered; do not reorder):\n"
            f"{candidates}\n\n"
            "Return short key reasons and at most one caution per product."
        )
        return await self.run(prompt, AgentDependencies(trace_id=trace_id))


class EvidenceAdvisor(StructuredAdvisor):
    """Reviews claims already flagged by the deterministic verifier."""

    name = "EvidenceAdvisor"
    output_type = EvidenceReview
    instructions = (
        "You review product recommendation claims against the evidence summary given. "
        "Do not invent evidence and do not assert that a claim is supported unless the "
        "summary contains support for it. Only add concerns; never remove existing ones."
    )

    async def advise(
        self,
        raw_query: str,
        items: list[dict],
        trace_id: str,
    ) -> Optional[EvidenceReview]:
        if not items:
            return None
        prompt = (
            f"User request:\n{raw_query}\n\n"
            "Recommendation evidence summary:\n"
            f"{items}\n\n"
            "For each product id, say whether its claims are supported and name at most "
            "one concrete unsupported claim."
        )
        return await self.run(prompt, AgentDependencies(trace_id=trace_id))
