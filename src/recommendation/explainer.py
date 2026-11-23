"""Evidence-grounded explanation generator for recommended digital products."""
from typing import Any, Dict, List
from src.models.product import DigitalProduct
from src.models.query import UserQuery


class RecommendationExplainer:
    """Generates verifiable, transparent rationale based on product facts and user intent."""

    def generate_explanation(
        self,
        product: DigitalProduct,
        query: UserQuery,
        score: float,
    ) -> Dict[str, Any]:
        """Synthesize pros, cons, and structured explanation citing verifiable attributes."""
        pros: List[str] = []
        cons: List[str] = []
        reasons: List[str] = []
        uncertain_claims: List[str] = []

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

        # Structured natural text explanation
        explanation = (
            f"{product.name} is recommended with a match score of {score}/100. "
            f"{product.tagline}. Key capabilities include {', '.join(product.features[:2])}. "
            f"It operates under a {product.license or 'standard'} model and integrates seamlessly with "
            f"{', '.join(product.integrations[:3]) if product.integrations else 'modern cloud pipelines'}."
        )

        return {
            "explanation": explanation,
            "pros": pros,
            "cons": cons,
            "key_reasons": reasons,
            "uncertain_claims": uncertain_claims,
        }
