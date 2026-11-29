"""Recommendation engine with multi-factor constraint evaluation and a copy-ready card snippet."""

from typing import List, Tuple
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.models.recommendation import RecommendationItem
from src.recommendation.explainer import RecommendationExplainer, KeyReasonsSnippetBuilder


class RecommendationEngine:
    """Evaluates candidates, enforces hard constraints, and scores recommendations."""

    def __init__(self):
        self.explainer = RecommendationExplainer()
        self.snippet_builder = KeyReasonsSnippetBuilder()

    def process_recommendations(
        self,
        scored_candidates: List[Tuple[DigitalProduct, float]],
        query: UserQuery,
    ) -> List[RecommendationItem]:
        """Convert retrieved and scored candidates into explainable RecommendationItems."""
        items: List[RecommendationItem] = []

        for rank, (product, retrieval_score) in enumerate(scored_candidates, start=1):
            # Calculate granular sub-scores
            semantic_score = round(float(retrieval_score), 4)

            # Feature match score
            req_features = [f.lower() for f in query.required_features]
            prod_features = " ".join(product.features).lower()
            if req_features:
                matches = sum(1 for rf in req_features if rf in prod_features)
                feature_score = round(matches / len(req_features), 4)
            else:
                feature_score = 0.90

            # Budget fit score
            price = product.pricing.starting_price_usd_monthly or 0.0
            if query.max_monthly_budget is not None:
                if price <= query.max_monthly_budget:
                    budget_score = 1.0
                elif product.pricing.free_tier_available:
                    budget_score = 0.65
                else:
                    budget_score = 0.20
            else:
                budget_score = 1.0

            # Open-source constraint check
            license_score = 1.0
            if query.must_have_open_source:
                is_open = product.pricing.model.value == "Open Source" or "open-source" in product.tags or "Apache" in (product.license or "") or "MIT" in (product.license or "")
                license_score = 1.0 if is_open else 0.1

            # Composite final percentage (0-100)
            composite_score = round(
                (semantic_score * 0.40 + feature_score * 0.25 + budget_score * 0.20 + license_score * 0.15) * 100,
                2,
            )

            # Generate grounded explanation
            explanation_data = self.explainer.generate_explanation(product, query, composite_score)

            item = RecommendationItem(
                product=product,
                rank=rank,
                score=composite_score,
                semantic_similarity=semantic_score,
                feature_match_score=feature_score,
                budget_fit_score=budget_score,
                explanation=explanation_data["explanation"],
                pros=explanation_data["pros"],
                cons=explanation_data["cons"],
                key_reasons=explanation_data["key_reasons"],
                evidence_links=[product.source_url] + ([product.documentation_url] if product.documentation_url else []),
                confidence_level="High" if composite_score >= 80 else ("Medium" if composite_score >= 55 else "Low"),
                uncertain_claims=explanation_data.get("uncertain_claims", []),
                novelty_note=explanation_data.get("novelty_note", ""),
                key_reasons_snippet=self.snippet_builder.make_key_reasons_snippet(product, explanation_data["key_reasons"]),
            )
            items.append(item)

        items.sort(key=lambda x: x.score, reverse=True)
        # Update rank numbers after final composite sort
        for i, item in enumerate(items, start=1):
            item.rank = i

        return items
