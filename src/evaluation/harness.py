"""Offline evaluation harness with bootstrap confidence intervals.

The dataset's labels are derived from catalog attributes and record their
provenance; they are regression labels, not human relevance judgments. The
harness deliberately reports that provenance with every result.
"""
from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from statistics import mean
from typing import Any, Awaitable, Callable, Dict, Iterable, List, Mapping, Sequence


@dataclass(frozen=True)
class EvalQuery:
    query_id: str
    query: str
    expected_ids: List[str]
    constraints: Dict[str, Any] = field(default_factory=dict)
    split: str = "test"
    label_source: str = "unspecified"


def load_queries(path: str | Path) -> List[EvalQuery]:
    rows: List[EvalQuery] = []
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            raw = json.loads(line)
            rows.append(
                EvalQuery(
                    query_id=raw["query_id"],
                    query=raw["query"],
                    expected_ids=list(raw.get("expected_ids", [])),
                    constraints=dict(raw.get("constraints", {})),
                    split=raw.get("split", "test"),
                    label_source=raw.get("label_source", "unspecified"),
                )
            )
    return rows


def ndcg_at_k(ranked: Sequence[str], relevant: Iterable[str], k: int = 5) -> float:
    relevant_set = set(relevant)
    dcg = sum(
        1.0 / math.log2(index + 2)
        for index, item in enumerate(ranked[:k])
        if item in relevant_set
    )
    ideal = sum(1.0 / math.log2(index + 2) for index in range(min(len(relevant_set), k)))
    return dcg / ideal if ideal else 0.0


def mrr(ranked: Sequence[str], relevant: Iterable[str]) -> float:
    relevant_set = set(relevant)
    for index, item in enumerate(ranked):
        if item in relevant_set:
            return 1.0 / (index + 1)
    return 0.0


def precision_at_k(ranked: Sequence[str], relevant: Iterable[str], k: int = 5) -> float:
    relevant_set = set(relevant)
    if k <= 0:
        return 0.0
    return sum(1 for item in ranked[:k] if item in relevant_set) / k


def satisfies_constraints(
    product_ids: Sequence[str],
    constraints: Mapping[str, Any],
    products: Mapping[str, Any],
) -> bool:
    if not constraints or not product_ids:
        return True
    product = products.get(product_ids[0])
    if product is None:
        return False
    category = constraints.get("category")
    if category and getattr(product.category, "value", product.category) != category:
        return False
    max_price = constraints.get("max_price")
    if max_price is not None:
        price = product.pricing.starting_price_usd_monthly
        if price is not None and price > max_price:
            return False
    if constraints.get("free_tier") and not product.pricing.free_tier_available:
        return False
    required = constraints.get("required_feature")
    if required:
        haystack = " ".join(product.features).lower()
        if required.lower() not in haystack:
            return False
    return True


def bootstrap_ci(
    values: Sequence[float], *, iterations: int = 1000, seed: int = 7
) -> Dict[str, float]:
    if not values:
        return {"mean": 0.0, "low": 0.0, "high": 0.0}
    rng = random.Random(seed)
    samples = sorted(
        mean(rng.choices(values, k=len(values))) for _ in range(iterations)
    )
    return {
        "mean": round(mean(values), 4),
        "low": round(samples[int(0.025 * iterations)], 4),
        "high": round(samples[int(0.975 * iterations) - 1], 4),
    }


Arm = Callable[[str], Awaitable[Sequence[str]]]


async def evaluate(
    arms: Mapping[str, Arm],
    queries: Sequence[EvalQuery],
    *,
    products: Mapping[str, Any],
    k: int = 5,
) -> Dict[str, Any]:
    report: Dict[str, Any] = {
        "query_count": len(queries),
        "k": k,
        "label_sources": sorted({q.label_source for q in queries}),
        "arms": {},
    }
    for name, arm in arms.items():
        rows = []
        for query in queries:
            ranked = list(await arm(query.query))
            rows.append(
                {
                    "query_id": query.query_id,
                    "ndcg": ndcg_at_k(ranked, query.expected_ids, k),
                    "mrr": mrr(ranked, query.expected_ids),
                    "precision": precision_at_k(ranked, query.expected_ids, k),
                    "constraints": float(
                        satisfies_constraints(ranked, query.constraints, products)
                    ),
                    "ranked_ids": ranked[:k],
                }
            )
        report["arms"][name] = {
            "ndcg_at_k": bootstrap_ci([row["ndcg"] for row in rows]),
            "mrr": bootstrap_ci([row["mrr"] for row in rows]),
            "precision_at_k": bootstrap_ci([row["precision"] for row in rows]),
            "constraint_satisfaction": bootstrap_ci(
                [row["constraints"] for row in rows]
            ),
            "per_query": rows,
        }
    return report
