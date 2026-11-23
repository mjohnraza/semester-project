"""Cross-feature reranker scoring relevance and constraint satisfaction."""
from typing import List, Tuple
from src.models.product import DigitalProduct
from src.models.query import UserQuery


class ProductReranker:
    """Reranks candidate products considering multi-factor relevance."""

    @staticmethod
    def rerank(
        candidates: List[Tuple[DigitalProduct, float]],
        query: UserQuery,
        top_k: int = 5,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Score each candidate product on semantic fit, constraints, and popularity."""
        reranked: List[Tuple[DigitalProduct, float]] = []

        query_terms = set(query.raw_query.lower().split())
        required_features_lower = [f.lower() for f in query.required_features]

        for product, base_retrieval_score in candidates:
            score = base_retrieval_score * 0.45  # 45% base retrieval similarity

            # Category boost (15%)
            if query.category and product.category == query.category:
                score += 0.15

            # Budget constraint check (20%)
            budget_fit = 1.0
            if query.max_monthly_budget is not None:
                prod_price = product.pricing.starting_price_usd_monthly or 0.0
                if prod_price > query.max_monthly_budget:
                    # Penalize products exceeding budget unless free tier exists
                    budget_fit = 0.3 if product.pricing.free_tier_available else 0.05
                else:
                    budget_fit = 1.0
            score += budget_fit * 0.20

            # Feature match score (10%)
            prod_features_text = " ".join(product.features).lower()
            if required_features_lower:
                matched_features = sum(1 for req in required_features_lower if req in prod_features_text)
                feature_ratio = matched_features / len(required_features_lower)
                score += feature_ratio * 0.10
            else:
                score += 0.08

            # Popularity & verification boost (10%)
            verification_boost = 0.05 if product.verified else 0.0
            pop_boost = product.popularity_score * 0.05
            score += verification_boost + pop_boost

            # Normalize to 0-1 range
            normalized_score = min(max(score, 0.0), 1.0)
            reranked.append((product, normalized_score))

        reranked.sort(key=lambda x: x[1], reverse=True)
        return reranked[:top_k]
