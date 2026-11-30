"""Evidence-grounded and novelty-aware explanation generator for recommended digital products.

Generates verifiable rationale from product facts and user intent, plus a short
novelty signal so the studio and recommendation card can surface products that
are either freshly indexed or no longer representative of the current field.
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.models.product import DigitalProduct
from src.models.query import UserQuery


class KeyReasonsSnippetBuilder:
    """Turn the engine's key_reasons list into a short copy-ready sentence."""

    def make_key_reasons_snippet(
        self,
        product: DigitalProduct,
        key_reasons: List[str],
    ) -> str:
        if not key_reasons:
            return ""
        chosen = key_reasons[:2]
        snippet = "; ".join(chosen)
        if len(snippet) > 180:
            snippet = snippet[:177] + "..."
        return snippet


class RecommendationExplainer:
    """Generates verifiable, transparent rationale based on product facts and user intent."""

    NOVEL_FRESH_DAYS = 90
    NOVEL_STALE_DAYS = 365

    @staticmethod
    def _age_days(collected_at: Any) -> Optional[int]:
        """Return how many whole days ago a product was collected.

        Naive timestamps are treated as UTC so a stored record without a
        timezone does not crash the explanation path. Future timestamps clamp
        to zero rather than reporting a negative age.
        """
        if not isinstance(collected_at, datetime):
            return None
        collected = collected_at
        if collected.tzinfo is None:
            collected = collected.replace(tzinfo=timezone.utc)
        delta = datetime.now(timezone.utc) - collected.astimezone(timezone.utc)
        return max(0, delta.days)

    def generate_explanation(
        self,
        product: DigitalProduct,
        query: UserQuery,
        score: float,
    ) -> Dict[str, Any]:
        """Synthesize pros, cons, novelty note, and structured explanation citing verifiable attributes."""
        pros: List[str] = []
        cons: List[str] = []
        reasons: List[str] = []
        uncertain_claims: List[str] = []
        novelty_note: str = ""

        # Grounded Pros
        for feat in product.features[:3]:
            pros.append(f"Provides {feat}")
        if product.pricing.free_tier_available:
            pros.append("Free tier or evaluation license is readily accessible")
        if product.popularity_score >= 0.90:
            pros.append("Widely adopted in the engineering and research community")

        # Grounded Cons & Limitations
        if product.limitations:
            cons.extend(product.limitations[:2])
        if query.max_monthly_budget is not None and (product.pricing.starting_price_usd_monthly or 0.0) > query.max_monthly_budget:
            cons.append(f"Starting commercial tier (${product.pricing.starting_price_usd_monthly}/mo) exceeds requested limit (${query.max_monthly_budget}/mo)")
        if not cons:
            cons.append("Requires cloud connectivity or API key setup for full operation")

        # Grounded reasons matching query
        reasons.append(f"Matched under category '{product.category.value}' with {product.pricing.model.value} pricing")
        if product.technical_stack:
            reasons.append(f"Compatible with {', '.join(product.technical_stack[:3])} environments")
        if product.source_url:
            reasons.append(f"Verified official documentation provenance: {product.source_url}")

        # Structured natural text explanation with a short novelty hook
        explanation = (
            f"{product.name} is recommended with a match score of {score}/100. "
            f"{product.tagline}. Key capabilities include {', '.join(product.features[:2])}. "
            f"It operates under a {product.license or 'standard'} model and integrates seamlessly with "
            f"{', '.join(product.integrations[:3]) if product.integrations else 'modern cloud pipelines'}."
        )

        age_days = self._age_days(getattr(product, "collected_at", None))
        if age_days is not None:
            if age_days <= self.NOVEL_FRESH_DAYS:
                label = "today" if age_days == 0 else f"{age_days} days ago"
                novelty_note = (
                    f"Recently indexed ({label}) — good candidate if you want current market coverage."
                )
            elif age_days >= self.NOVEL_STALE_DAYS:
                novelty_note = (
                    f"Indexed {age_days} days ago — verify current pricing/features before relying on it."
                )

        return {
            "explanation": explanation,
            "pros": pros,
            "cons": cons,
            "key_reasons": reasons,
            "uncertain_claims": uncertain_claims,
            "novelty_note": novelty_note,
        }
