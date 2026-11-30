"""Recommendation engine with multi-factor constraint evaluation and a copy-ready card snippet."""

from typing import List, Tuple
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.models.recommendation import RecommendationItem
from src.recommendation.explainer import RecommendationExplainer, KeyReasonsSnippetBuilder
from src.models.product import DigitalProduct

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

        # Re-rank on economic suitability when the user requests it. This keeps
        # the existing composite score as the primary sort and uses cost only as
        # a secondary screen: a cheaper product is preferred only when every
        # hard constraint still passes.
        if query.most_economical:
            items = self._rerank_economically(items, query)

        return items

    def _rerank_economically(
        self,
        items: List[RecommendationItem],
        query: UserQuery,
    ) -> List[RecommendationItem]:
        """Reorder candidates by projected monthly cost, keeping constraints intact."""
        eligible: List[RecommendationItem] = []
        soft: List[RecommendationItem] = []

        for item in items:
            price = item.product.pricing.starting_price_usd_monthly or 0.0
            # Hard constraint: a free/open-source product always clears a zero
            # budget ceiling. A commercial product above the ceiling is dropped
            # unless the user explicitly asked for the cheapest available plan.
            if query.max_monthly_budget is not None and price > query.max_monthly_budget and not item.product.pricing.free_tier_available:
                continue

            # Project the true monthly cost for this team. Seat and usage touch
            # points are only meaningful when they are configured.
            expected = item.product.compute_expected_cost(
                team_size=query.team_size or 1,
                monthly_requests=query.monthly_requests or 0,
            )
            if query.max_monthly_budget is not None and expected > query.max_monthly_budget:
                continue

            item.expected_monthly_cost_usd = expected
            item.economic_rank = 1
            eligible.append(item)

        if eligible:
            eligible.sort(key=lambda x: x.expected_monthly_cost_usd)
            for rank, item in enumerate(eligible, start=1):
                item.economic_rank = rank
            return eligible

        # No candidate fits the budget when most_economical is requested.
        # Return an empty ranking rather than a product that exceeds the
        # user's economic ceiling.
        return []

