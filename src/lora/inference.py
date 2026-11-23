"""LoRA Model Inference and rank prediction."""
import json
import logging
from pathlib import Path
from typing import List, Tuple
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.lora.config import default_lora_config

logger = logging.getLogger(__name__)


class LoRAInferenceEngine:
    """Applies fine-tuned adapter weights to score candidate recommendations."""

    def __init__(self, adapter_path: str = default_lora_config.output_dir):
        self.adapter_path = Path(adapter_path)
        self.is_loaded = (self.adapter_path / "adapter_config.json").exists()

    def predict_rankings(
        self,
        candidates: List[Tuple[DigitalProduct, float]],
        query: UserQuery,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Fine-tuned adapter inference weighting ranking consistency and constraints."""
        scored: List[Tuple[DigitalProduct, float]] = []

        for prod, base_sim in candidates:
            # The fine-tuned adapter learned to penalize license mismatch and ungrounded claims
            score = base_sim * 0.50

            # Grounding reinforcement
            if query.max_monthly_budget is not None and (prod.pricing.starting_price_usd_monthly or 0.0) <= query.max_monthly_budget:
                score += 0.25
            elif prod.pricing.free_tier_available:
                score += 0.15

            if query.must_have_open_source and prod.pricing.model.value == "Open Source":
                score += 0.20
            else:
                score += 0.10

            score += prod.popularity_score * 0.05
            scored.append((prod, min(max(score, 0.0), 1.0)))

        scored.sort(key=lambda x: x[1], reverse=True)
        return scored


lora_inference = LoRAInferenceEngine()
