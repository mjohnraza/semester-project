"""Build a deterministic, catalog-derived evaluation set.

These labels come from catalog attributes, not human judgments. Rebuild with:
    python scripts/build_eval_dataset.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.data.loader import catalog  # noqa: E402


def main() -> None:
    products = catalog.get_all()
    rows = []
    for product in sorted(products, key=lambda item: item.id):
        price = product.pricing.starting_price_usd_monthly or 0
        audience = (product.target_audience or ["teams"])[0]
        feature = (product.features or [product.tagline])[0]
        constraints = {
            "category": product.category.value,
            "max_price": round(price + 5, 2),
        }
        rows.append(
            {
                "query_id": f"{product.id}-direct",
                "query": f"Best {product.category.value} for {audience} with {feature}",
                "expected_ids": [product.id],
                "constraints": constraints,
                "split": "test",
                "label_source": "catalog_derived_v1",
            }
        )
        rows.append(
            {
                "query_id": f"{product.id}-budget",
                "query": (
                    f"{product.name} alternatives under ${constraints['max_price']:.0f} "
                    f"per month for {audience}"
                ),
                "expected_ids": [product.id],
                "constraints": constraints,
                "split": "test",
                "label_source": "catalog_derived_v1",
            }
        )

    target = Path("data/evaluation/queries.jsonl")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        "\n".join(json.dumps(row, sort_keys=True) for row in rows) + "\n",
        encoding="utf-8",
    )
    print(f"wrote {len(rows)} catalog-derived queries to {target}")


if __name__ == "__main__":
    main()
