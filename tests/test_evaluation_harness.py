from __future__ import annotations

import pytest

from src.evaluation.harness import (
    EvalQuery,
    bootstrap_ci,
    evaluate,
    mrr,
    ndcg_at_k,
    precision_at_k,
)


class _Product:
    def __init__(self, category, price=10.0, free=True, features=("SSO",)):
        self.category = type("C", (), {"value": category})()
        self.pricing = type(
            "P", (), {"starting_price_usd_monthly": price, "free_tier_available": free}
        )()
        self.features = list(features)


def test_ranking_metrics():
    assert ndcg_at_k(["a", "b"], {"a"}, 5) == 1.0
    assert ndcg_at_k(["b", "a"], {"a"}, 5) < 1.0
    assert mrr(["x", "a"], {"a"}) == 0.5
    assert mrr(["x"], {"a"}) == 0.0
    assert precision_at_k(["a", "b"], {"a"}, 2) == 0.5


def test_bootstrap_ci_is_deterministic_and_bounded():
    first = bootstrap_ci([0.0, 1.0, 1.0], iterations=200, seed=3)
    second = bootstrap_ci([0.0, 1.0, 1.0], iterations=200, seed=3)
    assert first == second
    assert first["low"] <= first["mean"] <= first["high"]
    assert bootstrap_ci([]) == {"mean": 0.0, "low": 0.0, "high": 0.0}


@pytest.mark.asyncio
async def test_evaluate_reports_metrics_and_provenance():
    products = {"p1": _Product("AI Tools")}

    async def arm(query: str):
        assert query
        return ["p1", "p2"]

    report = await evaluate(
        {"fake": arm},
        [
            EvalQuery(
                query_id="q1",
                query="an ai tool",
                expected_ids=["p1"],
                constraints={"category": "AI Tools", "max_price": 20},
                label_source="catalog_derived_v1",
            )
        ],
        products=products,
    )
    assert report["query_count"] == 1
    assert report["label_sources"] == ["catalog_derived_v1"]
    assert report["arms"]["fake"]["ndcg_at_k"]["mean"] == 1.0
    assert report["arms"]["fake"]["constraint_satisfaction"]["mean"] == 1.0
