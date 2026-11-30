"""Catalog freshness checks: staleness, dead sources, and price/content diffs."""
from __future__ import annotations

import hashlib
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

_PRICE_RE = re.compile(r"\$\s?([0-9]+(?:[.,][0-9]{2})?)\s*(?:/|per\s+)?(?:mo|month|monthly)?", re.I)


@dataclass(frozen=True)
class CatalogChange:
    product_id: str
    field: str
    old: str
    new: str
    detected_at: str


def extract_price(text: str) -> Optional[float]:
    match = _PRICE_RE.search(text or "")
    if not match:
        return None
    try:
        return round(float(match.group(1).replace(",", ".")), 2)
    except ValueError:
        return None


class FreshnessStore:
    def __init__(self, path: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS catalog_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id TEXT NOT NULL,
                field TEXT NOT NULL,
                old_value TEXT NOT NULL,
                new_value TEXT NOT NULL,
                detected_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS catalog_checks (
                product_id TEXT PRIMARY KEY,
                checked_at TEXT NOT NULL,
                ok INTEGER NOT NULL,
                page_hash TEXT NOT NULL DEFAULT '',
                price REAL,
                error TEXT NOT NULL DEFAULT ''
            );
            """
        )
        self._conn.commit()

    def record_check(
        self,
        product_id: str,
        *,
        ok: bool,
        page_hash: str = "",
        price: Optional[float] = None,
        error: str = "",
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO catalog_checks (product_id, checked_at, ok, page_hash, price, error)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(product_id) DO UPDATE SET
                checked_at=excluded.checked_at, ok=excluded.ok,
                page_hash=excluded.page_hash, price=excluded.price, error=excluded.error
            """,
            (product_id, datetime.now(timezone.utc).isoformat(), 1 if ok else 0, page_hash, price, error),
        )
        self._conn.commit()

    def last_check(self, product_id: str) -> Optional[Dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM catalog_checks WHERE product_id=?", (product_id,)
        ).fetchone()
        return dict(row) if row else None

    def record_change(self, change: CatalogChange) -> None:
        self._conn.execute(
            """INSERT INTO catalog_changes
               (product_id, field, old_value, new_value, detected_at)
               VALUES (?, ?, ?, ?, ?)""",
            (change.product_id, change.field, change.old, change.new, change.detected_at),
        )
        self._conn.commit()

    def changes(self, product_id: Optional[str] = None, limit: int = 50) -> List[Dict[str, Any]]:
        if product_id:
            rows = self._conn.execute(
                "SELECT * FROM catalog_changes WHERE product_id=? ORDER BY id DESC LIMIT ?",
                (product_id, max(1, min(limit, 200))),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM catalog_changes ORDER BY id DESC LIMIT ?",
                (max(1, min(limit, 200)),),
            ).fetchall()
        return [dict(row) for row in rows]


def find_stale(
    products: Sequence[Any],
    *,
    max_age_days: int,
    now: Optional[datetime] = None,
) -> List[Any]:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max(0, max_age_days))
    stale = []
    for product in products:
        collected = product.collected_at
        if collected.tzinfo is None:
            collected = collected.replace(tzinfo=timezone.utc)
        if collected <= cutoff:
            stale.append(product)
    return stale


def diff_snapshot(
    product: Any,
    html: str,
    *,
    store: FreshnessStore,
) -> List[CatalogChange]:
    """Compare a fetched page with the stored product; record real changes only."""
    page_hash = hashlib.sha256((html or "").encode("utf-8", "ignore")).hexdigest()
    previous = store.last_check(product.id) or {}
    detected_at = datetime.now(timezone.utc).isoformat()
    changes: List[CatalogChange] = []

    price = extract_price(html)
    old_price = product.pricing.starting_price_usd_monthly
    if price is not None and old_price is not None and abs(price - old_price) >= 0.01:
        changes.append(
            CatalogChange(product.id, "price", f"{old_price:.2f}", f"{price:.2f}", detected_at)
        )

    if previous.get("page_hash") and previous["page_hash"] != page_hash:
        changes.append(
            CatalogChange(product.id, "page_content", previous["page_hash"][:12], page_hash[:12], detected_at)
        )

    store.record_check(product.id, ok=True, page_hash=page_hash, price=price)
    for change in changes:
        store.record_change(change)
    return changes


def check_products(
    products: Sequence[Any],
    *,
    fetcher: Callable[[str], str],
    store: FreshnessStore,
    max_age_days: int,
    limit: int = 10,
) -> Dict[str, Any]:
    """Check up to ``limit`` stale products, recording dead links honestly."""
    stale = find_stale(products, max_age_days=max_age_days)[: max(1, limit)]
    checked = 0
    dead: List[Dict[str, str]] = []
    changes: List[CatalogChange] = []
    for product in stale:
        try:
            html = fetcher(product.source_url)
        except Exception as exc:  # noqa: BLE001 - dead source is a finding
            store.record_check(product.id, ok=False, error=str(exc))
            dead.append({"product_id": product.id, "error": str(exc)})
            continue
        changes.extend(diff_snapshot(product, html, store=store))
        checked += 1
    return {"checked": checked, "dead": dead, "changes": [c.__dict__ for c in changes]}
