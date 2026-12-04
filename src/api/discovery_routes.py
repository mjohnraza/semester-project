"""Nearest-product fallback for discoveries that match nothing.

The relevance gate in the retrieval pipeline is deliberately strict: unrelated
words must not become recommendations. When that leaves the user with zero
results, this endpoint ranks the catalog by name/description closeness so the
UI can offer a next step instead of a dead end.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Dict, List

from fastapi import APIRouter, Query

from src.data.loader import catalog

router = APIRouter(prefix="/api/discover", tags=["discover"])


def _normalize(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9 ]+", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def _tokens(text: str) -> set[str]:
    return set(_normalize(text).split())


def nearest_products(query: str, limit: int = 4) -> List[Dict[str, Any]]:
    """Rank catalog products by lexical closeness to a query.

    These are suggestions, not verified matches: scores are similarity only and
    never claim constraint satisfaction.
    """
    query_text = (query or "").strip()
    if not query_text:
        return []

    query_norm = _normalize(query_text)
    query_tokens = _tokens(query_text)
    ranked: List[Dict[str, Any]] = []

    for product in catalog.get_all():
        fields = " ".join(
            [
                product.name,
                product.tagline,
                product.category.value,
                product.description,
                " ".join(product.features),
                " ".join(product.tags),
            ]
        )
        fields_norm = _normalize(fields)
        overlap = len(query_tokens & _tokens(fields)) / max(1, len(query_tokens))
        name_ratio = SequenceMatcher(None, query_norm, _normalize(product.name)).ratio()
        containment = 1.0 if query_norm and query_norm in fields_norm else 0.0
        similarity = round(
            min(1.0, overlap * 0.55 + name_ratio * 0.30 + containment * 0.15), 4
        )
        reason = (
            "Shares terms with the catalog entry."
            if overlap > 0
            else "No direct term overlap; nearest catalog product by name and description."
        )
        ranked.append(
            {
                "product": product,
                "similarity": similarity,
                "reason": reason,
            }
        )

    ranked.sort(key=lambda item: (item["similarity"], item["product"].name), reverse=True)
    return ranked[: max(1, limit)]


@router.get("/suggestions")
async def suggest_nearest_products(
    q: str = Query(..., min_length=1, max_length=300),
    limit: int = Query(4, ge=1, le=8),
):
    """Closest catalog products for a query with no verified matches."""
    items = nearest_products(q, limit)
    return {
        "query": q,
        "note": (
            "No exact match in the verified catalog — these are the nearest "
            "products, not constraint-checked recommendations."
        ),
        "items": [
            {
                "product": item["product"].model_dump(mode="json"),
                "similarity": item["similarity"],
                "reason": item["reason"],
            }
            for item in items
        ],
    }
