"""Layer 1: deterministic-first routing.

Simple catalog lookups and structured filters do not need a generative model.
The router recognises those requests after requirement analysis and returns
catalog candidates directly, so the workflow can skip web research and model
reranking while still producing grounded explanations.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple

from src.config import settings
from src.lora.vllm_client import filter_hard_constraints
from src.models.product import DigitalProduct
from src.models.query import UserQuery

_DETERMINISTIC_VERBS = re.compile(
    r"\b(?:list|show|display|browse|filter|find|lookup|look\s+up|details?|info|"
    r"information|compare|all)\b",
    re.IGNORECASE,
)
_REASONING_TERMS = re.compile(
    r"\b(?:best|recommend\w*|suggest\w*|rank\w*|why|should|choose|pick|ideal|top|better)\b",
    re.IGNORECASE,
)
_PRICE_TERMS = re.compile(r"\b(?:cheap\w*|price\w*|cost\w*|budget)\b", re.IGNORECASE)
_PRODUCT_ID = re.compile(r"\b[a-z0-9]+(?:-[a-z0-9]+)+\b", re.IGNORECASE)


@dataclass
class DeterministicPlan:
    """Result of deterministic routing."""

    handled: bool
    reason: str
    intent: str = "none"
    candidates: List[Tuple[DigitalProduct, float]] = field(default_factory=list)


class DeterministicRequestRouter:
    """Identify requests that a catalog lookup/filter can answer without a model."""

    def plan(
        self,
        query: UserQuery,
        products: Sequence[DigitalProduct],
    ) -> DeterministicPlan:
        if not settings.deterministic_first_enabled:
            return DeterministicPlan(False, "Deterministic-first routing is disabled.")

        # Explicit URLs are a research request, even when the path contains a
        # catalog slug; keep them on the grounded fetch path.
        if "http://" in query.raw_query.lower() or "https://" in query.raw_query.lower():
            return DeterministicPlan(False, "Request contains an explicit URL to research.")

        by_id = {product.id: product for product in products}
        matched: List[Tuple[DigitalProduct, float]] = []
        seen: set[str] = set()
        for token in _PRODUCT_ID.findall(query.raw_query):
            product = by_id.get(token.lower())
            if product is not None and product.id not in seen:
                seen.add(product.id)
                matched.append((product, 1.0))
        if matched:
            return DeterministicPlan(
                handled=True,
                reason="Exact product ID lookup: " + ", ".join(seen) + ".",
                intent="product_lookup",
                candidates=matched,
            )

        if not _DETERMINISTIC_VERBS.search(query.raw_query):
            return DeterministicPlan(False, "Request needs reasoning or discovery.")
        if _REASONING_TERMS.search(query.raw_query):
            return DeterministicPlan(False, "Request asks for a judgement, not a lookup.")

        scored = [(product, float(product.popularity_score)) for product in products]
        eligible = filter_hard_constraints(query, scored)
        if not eligible:
            return DeterministicPlan(
                handled=True,
                reason="Structured filter matched no catalog products.",
                intent="catalog_filter",
                candidates=[],
            )

        if _PRICE_TERMS.search(query.raw_query):
            eligible.sort(
                key=lambda item: (
                    item[0].pricing.starting_price_usd_monthly is None,
                    item[0].pricing.starting_price_usd_monthly or 0.0,
                    -item[0].popularity_score,
                )
            )
            intent = "catalog_price_compare"
        else:
            eligible.sort(key=lambda item: item[0].popularity_score, reverse=True)
            intent = "catalog_filter"

        return DeterministicPlan(
            handled=True,
            reason=f"Structured {intent} answered from the catalog without a model.",
            intent=intent,
            candidates=eligible[: query.top_k],
        )


deterministic_router = DeterministicRequestRouter()
