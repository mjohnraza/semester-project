"""Ranking agent with deterministic constraints and optional vLLM LoRA reranking.

The ordering itself stays with :class:`RecommendationEngine` and the optional
vLLM LoRA adapter. PydanticAI only adds short, record-grounded notes to the
already chosen items; it cannot reorder or add products.
"""
import asyncio
import logging
from typing import Optional
from src.agents.ai_runtime import RankingAdvisor
from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.config import settings
from src.lora.puter_client import PuterClient, filter_hard_constraints
from src.lora.vllm_client import VLLMLoRAClient
from src.optimization.model_router import model_tier_router
from src.recommendation.engine import RecommendationEngine
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class RankingAgent(BaseAgent):
    """Applies hard filters, heuristic scoring, and optional trained-LoRA reranking."""

    def __init__(self, narrative_advisor: Optional[RankingAdvisor] = None):
        super().__init__(name="RankingAgent", role="Multi-factor ranking and grounded explanations")
        self.engine = RecommendationEngine()
        self.puter_client = PuterClient()
        # Legacy vLLM fallback for local LoRA adapter
        self.vllm_client = VLLMLoRAClient()
        self.narrative_advisor = (
            narrative_advisor if narrative_advisor is not None else RankingAdvisor()
        )

    @trace_agent_execution(agent_name="RankingAgent", event_type="rank_products")
    async def process(self, state: AgentState) -> AgentState:
        # Mandatory constraints are applied before any generative ranking.
        eligible_candidates = filter_hard_constraints(state.query, state.retrieved_candidates)
        eligible_ids = {product.id for product, _score in eligible_candidates}

        ranked_items = self.engine.process_recommendations(
            scored_candidates=eligible_candidates,
            query=state.query,
        )
        ranked_items = [item for item in ranked_items if item.product.id in eligible_ids]

        decision = model_tier_router.select(
            state.query,
            len(eligible_candidates),
            deterministic=state.deterministic_path,
        )
        state.model_tier = decision.tier.value
        state.model_routing_reason = decision.reason

        requested_ranker = str(getattr(state.query, "ranker", "auto") or "auto").lower()

        if requested_ranker == "deterministic":
            # The caller chose this: no model, whatever the router would prefer.
            state.model_adapter_used = "deterministic-requested"
            state.audit_notes.append(
                "Ranker choice: deterministic — the model was not invoked."
            )
        elif state.deterministic_path:
            # Layer 1: a deterministic request never invokes the model.
            state.model_adapter_used = "deterministic-no-model"
            state.audit_notes.append(
                "Deterministic path: model reranking skipped; catalog order retained."
            )
        elif requested_ranker == "lora" and not self.puter_client.enabled and not self.vllm_client.enabled:
            state.model_adapter_used = "lora-not-configured"
            state.audit_notes.append(
                "Ranker choice: LoRA requested, but no Puter auth token or vLLM "
                "endpoint is configured; the deterministic ranking is shown instead."
            )
        elif (self.puter_client.enabled or self.vllm_client.enabled) and eligible_candidates:
                        # Prefer Puter.js (cloud, 500+ models, no local server) over vLLM.
            client = self.puter_client if self.puter_client.enabled else self.vllm_client
            # Use the user-selected Puter model if provided, otherwise fall back
            # to the configured default.
            selected_model = getattr(state.query, "puter_model", None) or None
            try:
                async def _rerank_once():
                    if isinstance(client, PuterClient):
                        return await asyncio.wait_for(
                            client.rerank(
                                state.query, eligible_candidates,
                                model_name=selected_model or decision.model,
                            ),
                            timeout=settings.agent_step_timeout_seconds,
                        )
                    return await asyncio.wait_for(
                        client.rerank(state.query, eligible_candidates),
                        timeout=settings.agent_step_timeout_seconds,
                    )

                ordered_ids = await asyncio.wait_for(
                    _rerank_once(), timeout=settings.agent_step_timeout_seconds
                )
                order = {product_id: index for index, product_id in enumerate(ordered_ids)}
                ranked_items.sort(key=lambda item: order.get(item.product.id, len(order)))
                state.model_adapter_used = decision.model
                provider = "Puter.js" if isinstance(client, PuterClient) else "vLLM LoRA"
                state.audit_notes.append(
                    f"{provider} reranking succeeded using {decision.tier.value} tier "
                    f"model alias {decision.model}."
                )
            except Exception as exc:  # noqa: BLE001 - adapter too slow, keep deterministic ranking
                logger.warning(
                    "Model reranking timed out after %ss; retaining deterministic ranking: %s",
                    settings.agent_step_timeout_seconds, exc,
                )
                state.model_adapter_used = (
                    "lora-timeout"
                    if requested_ranker == "lora"
                    else "deterministic-fallback-ranker-timeout"
                )
                state.audit_notes.append(
                    f"Model reranking timed out after "
                    f"{settings.agent_step_timeout_seconds}s; deterministic ranking retained. "
                )
        else:
            state.model_adapter_used = "heuristic-only"
            if not eligible_candidates:
                state.audit_notes.append("No candidates satisfy the mandatory constraints.")

        for index, item in enumerate(ranked_items, start=1):
            item.rank = index

        state.ranked_items = ranked_items

        # PydanticAI narrative: grounded key reasons for the top items only.
        narrative = (
            None
            if state.deterministic_path
            else await self.narrative_advisor.advise(
                state.query.raw_query,
            [
                {
                    "id": item.product.id,
                    "name": item.product.name,
                    "features": item.product.features[:6],
                    "tagline": item.product.tagline[:160],
                    "uncertain_claims": item.uncertain_claims[:4],
                }
                    for item in ranked_items[:3]
                ],
                state.trace_id,
            )
        )
        if narrative is not None:
            by_id = {item.product.id: item for item in ranked_items}
            notes_added = 0
            for note in narrative.notes:
                item = by_id.get(note.product_id)
                if item is None:
                    continue
                reason = " ".join(note.key_reason.split())[:240]
                if reason and reason not in item.key_reasons:
                    item.key_reasons = [*item.key_reasons, reason][:6]
                    notes_added += 1
                caution = " ".join((note.caution or "").split())[:240]
                if caution:
                    claim = f"Review note: {caution}"
                    if claim not in item.uncertain_claims:
                        item.uncertain_claims.append(claim)
                if item.uncertain_claims:
                    item.confidence_level = (
                        "Medium" if len(item.uncertain_claims) == 1 else "Low"
                    )
            if notes_added:
                state.audit_notes.append(
                    f"PydanticAI ranking advisor added {notes_added} grounded notes."
                )

        state.audit_notes.append(
            f"RankingAgent produced {len(ranked_items)} recommendations from "
            f"{len(eligible_candidates)} constraint-eligible candidates."
        )
        return state
