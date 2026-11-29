"""Layer 2: explicit model tiering.

The router maps the task's actual difficulty to a configured model alias. By
default every tier falls back to ``VLLM_MODEL`` so existing deployments are
unchanged; operators can point the tiers at small/mid/large served models.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional

from src.config import settings
from src.models.query import UserQuery


class ModelTier(str, Enum):
    SMALL = "small"
    MID = "mid"
    LARGE = "large"


@dataclass(frozen=True)
class ModelDecision:
    tier: ModelTier
    model: str
    reason: str


class ModelTierRouter:
    """Choose a model tier from constraints, candidate count, and query shape."""

    def select(
        self,
        query: UserQuery,
        candidate_count: int,
        *,
        deterministic: bool = False,
    ) -> ModelDecision:
        if not settings.model_routing_enabled:
            return ModelDecision(
                ModelTier.MID,
                settings.vllm_model,
                "Model routing is disabled; using VLLM_MODEL.",
            )

        if deterministic:
            return ModelDecision(
                ModelTier.SMALL,
                self._model_for(ModelTier.SMALL),
                "Deterministic request; no model should be invoked.",
            )

        constraint_count = sum(
            [
                query.category is not None,
                query.max_monthly_budget is not None,
                query.must_have_open_source,
                bool(query.required_features),
                bool(query.preferred_tech_stack),
            ]
        )
        word_count = len(query.raw_query.split())

        if constraint_count >= 4 or word_count > 28 or candidate_count > 12:
            return ModelDecision(
                ModelTier.LARGE,
                self._model_for(ModelTier.LARGE),
                "Complex constraints or broad candidate set need the large tier.",
            )
        if constraint_count <= 2 and word_count <= 16 and candidate_count <= 6:
            return ModelDecision(
                ModelTier.SMALL,
                self._model_for(ModelTier.SMALL),
                "Few constraints and candidates fit the small tier.",
            )
        return ModelDecision(
            ModelTier.MID,
            self._model_for(ModelTier.MID),
            "Moderate constraints and candidate set fit the mid tier.",
        )

    @staticmethod
    def _model_for(tier: ModelTier) -> str:
        configured: Optional[str] = {
            ModelTier.SMALL: settings.model_tier_small,
            ModelTier.MID: settings.model_tier_mid,
            ModelTier.LARGE: settings.model_tier_large,
        }[tier]
        return (configured or settings.vllm_model).strip()


model_tier_router = ModelTierRouter()
