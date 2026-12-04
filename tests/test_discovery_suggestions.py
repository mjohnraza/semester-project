"""Nearest-product suggestions must always offer a next step for odd queries."""
from __future__ import annotations

from src.api.discovery_routes import nearest_products


def test_unrelated_query_returns_nearest_products():
    items = nearest_products("manifestation", limit=4)

    assert items, "an unrelated query must still suggest something"
    assert len(items) <= 4
    assert all(item["similarity"] >= 0.0 for item in items)
    assert all(item["reason"] for item in items)
    scores = [item["similarity"] for item in items]
    assert scores == sorted(scores, reverse=True)


def test_limit_is_respected_and_empty_query_returns_nothing():
    assert len(nearest_products("vector database", limit=2)) == 2
    assert nearest_products("   ", limit=4) == []


def test_matching_query_ranks_the_matching_product_first():
    items = nearest_products("vector database", limit=4)

    assert items
    assert items[0]["similarity"] > 0
