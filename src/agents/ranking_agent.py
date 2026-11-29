"""Ranking agent with deterministic constraints and optional vLLM LoRA reranking."""
import logging

from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.lora.vllm_client import VLLMLoRAClient, filter_hard_constraints
from src.optimization.model_router import model_tier_router
from src.recommendation.engine import RecommendationEngine
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class RankingAgent(BaseAgent):
    """Applies hard filters, heuristic scoring, and optional trained-LoRA reranking."""

    def __init__(self):
        super().__init__(name="RankingAgent", role="Multi-factor ranking and grounded explanations")
        self.engine = RecommendationEngine()
        self.vllm_client = VLLMLoRAClient()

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

        if state.deterministic_path:
            # Layer 1: a deterministic request never invokes the model.
            state.model_adapter_used = "deterministic-no-model"
            state.audit_notes.append(
                "Deterministic path: model reranking skipped; catalog order retained."
            )
        elif self.vllm_client.enabled and eligible_candidates:
            try:
                if isinstance(self.vllm_client, VLLMLoRAClient):
                    ordered_ids = await self.vllm_client.rerank(
                        state.query, eligible_candidates, model_name=decision.model
                    )
                else:
                    ordered_ids = await self.vllm_client.rerank(state.query, eligible_candidates)
                order = {product_id: index for index, product_id in enumerate(ordered_ids)}
                ranked_items.sort(key=lambda item: order.get(item.product.id, len(order)))
                state.model_adapter_used = decision.model
                state.audit_notes.append(
                    f"VLLM LoRA reranking succeeded using {decision.tier.value} tier "
                    f"model alias {decision.model}."
                )
            except Exception as exc:  # noqa: BLE001 - any model failure must not break ranking
                logger.warning("vLLM LoRA reranking failed; retaining deterministic ranking: %s", exc)
                state.model_adapter_used = "heuristic-fallback-vllm-error"
                state.audit_notes.append("VLLM LoRA unavailable; deterministic ranking retained.")
        else:
            state.model_adapter_used = "heuristic-only"
            if not eligible_candidates:
                state.audit_notes.append("No candidates satisfy the mandatory constraints.")

        for index, item in enumerate(ranked_items, start=1):
            item.rank = index

        state.ranked_items = ranked_items
        state.audit_notes.append(
            f"RankingAgent produced {len(ranked_items)} recommendations from "
            f"{len(eligible_candidates)} constraint-eligible candidates."
        )
        return state
