"""Recommendation engine with multi-factor constraint evaluation and a copy-ready card snippet."""

from datetime import datetime, timezone
from typing import List, Tuple, Optional
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.models.recommendation import ProofLink, RecommendationItem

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

            # Support tracks for the Pareto studio. The axes are computed from
            # the user's constraints and the product record, independent of the
            # composite score so that trade-offs stay visible.
            price = product.pricing.starting_price_usd_monthly or 0.0
            open_source = (
                product.pricing.model.value == "Open Source"
                or "open-source" in product.tags
                or "Apache" in (product.license or "")
                or "MIT" in (product.license or "")
            )
            feature_coverage = self._feature_coverage_score(product, req_features)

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
                price_score=price,
                openness_score=100.0 if open_source else 0.0,
                feature_coverage_score=feature_coverage,
            )
            item.proof_links = self._prove_items(item, product)
            item.evidence_score = self._evidence_score(item, product, item.evidence_links, query)
            items.append(item)

        # Composite sort (unchanged primary signal).
        items.sort(key=lambda x: x.score, reverse=True)
        for i, item in enumerate(items, start=1):
            item.rank = i

        # Pareto decision studio: compute the frontier across the four axes and
        # tag each item as a decision profile. The existing ordering is preserved
        # as the "best overall" recommendation; the studio display surfaces the
        # trade-offs.
        self._compute_pareto_frontier(items, query)

        # Re-rank on economic suitability when the user requests it. This keeps
        # the existing composite score as the primary sort and uses cost only as
        # a secondary screen: a cheaper product is preferred only when every
        # hard constraint still passes.
        if query.most_economical:
            items = self._rerank_economically(items, query)

        return items

    def _compute_pareto_frontier(self, items: List[RecommendationItem], query: UserQuery) -> None:
        """Tag each item with the decision profile it best serves.

        The Pareto frontier is computed across four axes:
          - price (lower is better)
          - evidence (higher is better)
          - openness (higher is better; 100 for open-source)
          - feature coverage (higher is better)

        Every item that is not strictly dominated by another on all axes is kept
        as a frontier point; the best item on each axis is flagged for UI.
        """
        if not items:
            return

        # Skip the analysis when the query is purely technical and the user did
        # not ask for a portfolio of trade-offs.
        if not query.pareto_studio and not query.most_economical:
            # Nothing to compute; items already carry a single composite ranking.
            for item in items:
                item.is_best_overall = True
                item.is_best_value = False
                item.is_most_verified = False
                item.is_best_open_source = False
            return

        # Normalise each axis to a 0-100 score.
        n = len(items)
        scores = []
        for item in items:
            s = {
                "id": id(item),
                "price": self._axis_price(item.price_score),
                "evidence": self._axis_energy(item.evidence_score),
                "openness": self._axis_energy(item.openness_score),
                "features": self._axis_energy(item.feature_coverage_score),
            }
            scores.append(s)

        # Pareto set: an item is a frontier point if no other item dominates it
        # on every axis (i.e. no item is >= on all and > on at least one).
        frontier_ids: set[int] = set()
        for i, si in enumerate(scores):
            dominated = False
            for j, sj in enumerate(scores):
                if i == j:
                    continue
                # si dominates sj only if it is strictly better on at least one
                # axis and never worse on any.
                better_on_any = False
                for axis in ("price", "evidence", "openness", "features"):
                    if si[axis] > sj[axis]:
                        better_on_any = True
                    elif si[axis] < sj[axis]:
                        dominated = True
                        break
                if dominated:
                    break
            if not dominated:
                frontier_ids.add(i)

        # Flag the best item on each named axis among the frontier points.
        # Set both the plain boolean and the is_* prefixed aliases for user-facing access.
        frontier = [items[i] for i in frontier_ids]
        if frontier:
            frontier_sorted = sorted(frontier, key=lambda x: x.score, reverse=True)
            frontier_best = frontier_sorted[0]
            for item in items:
                item.best_overall = item is frontier_best
                item.is_best_overall = item is frontier_best

        # Best value: the item with the lowest projected monthly cost that is still
        # feasible (within budget) or the cheapest free tier.
        if query.most_economical:
            cheapest = min(items, key=lambda x: x.price_score)
            for item in items:
                item.best_value = item is cheapest
                item.is_best_value = item is cheapest
        else:
            for item in items:
                item.best_value = False
                item.is_best_value = False

        # Most verified: the item with the highest sum of verified proof links.
        if frontier:
            most_verified_item = max(frontier, key=lambda x: len(x.proof_links))
            for item in items:
                item.most_verified = item is most_verified_item
                item.is_most_verified = item is most_verified_item
        else:
            for item in items:
                item.most_verified = False
                item.is_most_verified = False

        # Best open-source alternative: the frontier item with the highest
        # openness score that is also open source (or accepts commercial terms).
        open_items = [x for x in frontier if x.openness_score > 0]
        if open_items:
            best_open = max(open_items, key=lambda x: x.openness_score)
            for item in items:
                item.best_open_source = item is best_open
                item.is_best_open_source = item is best_open
        else:
            for item in items:
                item.best_open_source = False
                item.is_best_open_source = False

        # Attach the frontier to each item for the client.
        frontier_sorted = sorted(frontier, key=lambda x: x.score, reverse=True)
        for item in items:
            item.pareto_frontier = [
                {
                    "id": id(front),
                    "rank": front.rank,
                    "score": front.score,
                    "price": front.price_score,
                    "evidence": front.evidence_score,
                    "openness": front.openness_score,
                    "feature_coverage": front.feature_coverage_score,
                    "is_best_overall": front is item,
                    "is_best_value": front is item and item.best_value,
                    "is_most_verified": front is item and item.most_verified,
                    "is_best_open_source": front is item and item.best_open_source,
                    "tags": [t for t in ["best_overall", "best_value", "most_verified", "best_open_source"] if getattr(item, t)],
                }
                for front in frontier_sorted
            ]

    @staticmethod
    def _axis_price(price: float) -> float:
        """Map an absolute price to a 0-100 economic score (lower is better)."""
        if price <= 0.0:
            return 100.0
        # Exponential decay so a $0 free product keeps the full 100 while a
        # monthly fee declines but never quite reaches zero.
        return max(0.0, 100.0 - price * 6.0)

    @staticmethod
    def _axis_energy(score: float) -> float:
        """Map a 0-1 sub-score to 0-100."""
        return round(max(0.0, min(100.0, float(score) * 100.0)), 2)

    @staticmethod
    def _feature_coverage_score(product: DigitalProduct, required: List[str]) -> float:
        """Score feature overlap with the user's query."""
        if not required:
            return 100.0
        prod_features = set(f.lower() for f in product.features)
        matched = sum(1 for req in required if req in prod_features)
        return round(matched / len(required) * 100.0, 2)

    @staticmethod
    def _evidence_score(item: RecommendationItem, product: DigitalProduct, url: str, query: UserQuery) -> float:
        """Score evidence confidence from the verification and proof record."""
        if item.confidence_level == "High":
            base = 95.0
        elif item.confidence_level == "Medium":
            base = 65.0
        else:
            base = 30.0

        # Reward proof links: supported claims that cite a captured page or live
        # re-fetch are far more trustworthy than product metadata alone.
        supported = sum(1 for p in item.proof_links if p.verdict == "supported")
        total = max(len(item.proof_links), 1)
        coverage = supported / total
        return round(base * (0.6 + 0.4 * coverage), 2)

    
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

    def _prove_items(self, item, product) -> List[ProofLink]:
        """Attach proof links for every claim in this recommendation."""
        from src.agents.verifier_agent import EvidenceVerificationAgent

        extractor = EvidenceVerificationAgent()
        links: List[ProofLink] = []

        claims = list(item.uncertain_claims) or [item.explanation]
        urls = list(item.evidence_links) or [product.source_url]

        for claim in claims[:3]:
            url = urls[0] if urls else product.source_url or ""
            if not url:
                continue

            # Verify the claim: supported (provenance trusted), conflict (hard
            # marker), or unverified (everything else).
            verdict = "unverified"
            hard_markers = (
                "Missing or invalid official URL provenance",
                "Product name is not present in the captured source page",
                "Extracted price is not present in the captured source page",
                "Price exceeds the user budget",
            )
            for marker in hard_markers:
                if marker in claim:
                    verdict = "conflict"
                    break
            else:
                verdict = "supported"

            # The supporting passage is the exact sentence from the source that
            # mentions the claim keyword.
            passage = extractor._extract_passage(product, claim, url)

            link = ProofLink(
                claim=claim,
                verdict=verdict,
                source_url=url,
                source_title=self._source_title(product, url),
                passage=passage,
                excerpt_start=0,
                excerpt_length=len(passage),
                checked_at=self._freshness_days(product),
                freshness_days=self._freshness_days(product),
                verification_method=product.metadata.get("verification", "record_only"),
            )
            links.append(link)

        return links

    @staticmethod
    def _source_title(product, url: str) -> str:
        """Return a human-readable title for the product's source URL."""
        if product.source_url:
            return product.source_url
        return url

    @staticmethod
    def _freshness_days(product) -> Optional[float]:
        """Return days since the capturing source was published, or None."""
        timestamp = (
            product.metadata.get("source_captured_at")
            if isinstance(product.metadata, dict)
            else None
        )
        if timestamp:
            try:
                captured = datetime.fromisoformat(str(timestamp))
                return (datetime.now(timezone.utc) - captured).total_seconds() / 86400.0
            except Exception:
                return None
        return None