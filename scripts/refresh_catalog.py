"""Check stale catalog sources for dead links and measured price changes.

    python scripts/refresh_catalog.py --limit 10 [--apply]

Without ``--apply`` this is read-only: it records checks/changes but does not
edit the catalog. With ``--apply``, detected starting prices are written back
and ``collected_at`` is refreshed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.catalog.maintenance import (  # noqa: E402
    FreshnessStore,
    check_products,
    extract_price,
)
from src.config import settings  # noqa: E402
from src.data.loader import catalog  # noqa: E402
from src.security.url_guard import safe_fetch  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    store = FreshnessStore(settings.catalog_maintenance_db)

    def fetch(url: str) -> str:
        return asyncio.run(safe_fetch(url))

    products = catalog.get_all()
    result = check_products(
        products,
        fetcher=fetch,
        store=store,
        max_age_days=settings.catalog_staleness_days,
        limit=args.limit,
    )
    if args.apply:
        by_id = {product.id: product for product in products}
        for change in result["changes"]:
            if change["field"] != "price":
                continue
            product = by_id.get(change["product_id"])
            if product is None:
                continue
            product.pricing.starting_price_usd_monthly = float(change["new"])
            product.collected_at = datetime.now(timezone.utc)
        catalog.save()
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
