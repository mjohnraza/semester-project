"""Cross-feature reranker scoring relevance, price fit, and constraint satisfaction."""
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from src.config import settings
from src.models.product import DigitalProduct
from src.models.query import UserQuery

DEFAULT_WEIGHTS = {"base": 0.45, "price": 0.35, "feature": 0.10, "popularity": 0.10}
_WEIGHT_KEYS = tuple(DEFAULT_WEIGHTS)
_active_cache: Tuple[float, Optional[Dict[str, float]]] = (0.0, None)


def active_weights() -> Optional[Dict[str, float]]:
    """Weights saved by the improvement loop, or None when nothing is applied."""
    global _active_cache
    path = Path(settings.tuning_active_weights_file)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        _active_cache = (0.0, None)
        return None
    if _active_cache[0] == mtime:
        return _active_cache[1]
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        weights = {key: max(0.0, float(raw[key])) for key in _WEIGHT_KEYS if key in raw}
    except (OSError, ValueError, TypeError):
        weights = None
    weights = weights if weights and set(weights) == set(_WEIGHT_KEYS) else None
    _active_cache = (mtime, weights)
    return weights

# Terms that signal the user is explicitly shopping for the cheapest / best price
_PRICE_HUNT_TERMS = frozenset({
    "cheap", "cheapest", "affordable", "budget", "free", "lowest",
    "inexpensive", "cost", "price", "pricing", "best price", "value",
    "best deal", "best possible price", "open source",
})


def _is_price_hunt(query: UserQuery) -> bool:
    """Return True when the query explicitly targets lowest cost."""
    lower = query.raw_query.lower()
    return (
        query.max_monthly_budget == 0
        or query.must_have_open_source
        or any(term in lower for term in _PRICE_HUNT_TERMS)
    )


class ProductReranker:
    """Reranks candidate products considering multi-factor relevance and price."""

    @staticmethod
    def rerank(
        candidates: List[Tuple[DigitalProduct, float]],
        query: UserQuery,
        top_k: int = 5,
        weights: Optional[Dict[str, float]] = None,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Score each candidate product on semantic fit, price, constraints, and popularity.

        Score breakdown (100 points):
          45 pts  – base retrieval similarity (BM25 + vector RRF)
          35 pts  – price / budget fit  (up from 20; primary sort signal)
          10 pts  – feature match
          10 pts  – popularity + verification
        """
        applied = dict(DEFAULT_WEIGHTS)
        applied.update(weights or active_weights() or {})
        reranked: List[Tuple[DigitalProduct, float]] = []

        required_features_lower = [f.lower() for f in query.required_features]
        price_hunting = _is_price_hunt(query)

        for product, base_retrieval_score in candidates:
            score = base_retrieval_score * applied["base"]

            # Category boost (embedded in retrieval; mild top-up)
            if query.category and product.category == query.category:
                score += 0.05

            # ----------------------------------------------------------------
            # Price / budget fit — 35 % weight (highest single factor)
            # ----------------------------------------------------------------
            prod_price = product.pricing.starting_price_usd_monthly or 0.0
            has_free = product.pricing.free_tier_available

            if query.max_monthly_budget is not None:
                budget = query.max_monthly_budget
                if prod_price <= budget:
                    if budget == 0 or prod_price == 0:
                        # Free / open-source: full marks
                        price_fit = 1.0
                    else:
                        # Reward cheaper products more within the budget window
                        # (1.0 for free-tier, scales down toward budget ceiling)
                        price_fit = max(0.6, 1.0 - (prod_price / max(budget, 1.0)) * 0.4)
                else:
                    # Over budget — keep alive only when a free tier exists
                    price_fit = 0.25 if has_free else 0.03
            elif price_hunting:
                # No explicit ceiling but user wants cheap — reward low/free products
                if prod_price == 0:
                    price_fit = 1.0
                elif prod_price <= 10:
                    price_fit = 0.85
                elif prod_price <= 25:
                    price_fit = 0.70
                elif prod_price <= 50:
                    price_fit = 0.55
                else:
                    price_fit = max(0.30, 1.0 - prod_price / 200.0)
            else:
                # No budget constraint and not price-hunting: neutral
                price_fit = 0.75

            score += price_fit * applied["price"]

            # ----------------------------------------------------------------
            # Feature match (10%)
            # ----------------------------------------------------------------
            prod_features_text = " ".join(product.features).lower()
            if required_features_lower:
                matched = sum(1 for req in required_features_lower if req in prod_features_text)
                score += (matched / len(required_features_lower)) * applied["feature"]
            else:
                score += applied["feature"] * 0.7

            # ----------------------------------------------------------------
            # Popularity + verification (10%)
            # ----------------------------------------------------------------
            score += (
                applied["popularity"] * (0.5 if product.verified else 0.0)
                + product.popularity_score * applied["popularity"] * 0.5
            )

            reranked.append((product, min(max(score, 0.0), 1.0)))

        reranked.sort(key=lambda x: x[1], reverse=True)
        return reranked[:top_k]
