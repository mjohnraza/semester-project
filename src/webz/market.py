"""Webz market intelligence: per-market review volume, top sources, language
density, freshness and delta against the previous scan.  This is the analytics
layer that fans directly into :mod:`src.appstore.service` and the Studio page's
opportunity narrative.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.webz.corpus import load_reviews
from src.webz.scoring import (
    _days_since,
    _parse_iso,
    language_density_score,
    review_count_score,
    reviewer_count_score,
    webz_score,
)
from src.webz.store import WebzStore

_RECORD_LEVEL_FIELDS = (
    "url",
    "uuid",
    "site",
    "site_full",
    "site_section",
    "section_title",
    "title",
    "title_full",
    "published",
    "main_image",
    "reviews_count",
    "reviewers_count",
    "country",
    "domain_rank",
    "domain_rank_updated",
    "language",
    "text",
)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def _days_since(timestamp: Optional[str]) -> Optional[float]:
    dt = _parse_iso(timestamp)
    if dt is None:
        return None
    return (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0


def scan() -> Dict[str, Any]:
    """Build the Webz analytics bundle for the Studio page.

    Returns per-market review volume, top sources, language density, freshness
    and delta-from-previous-scan.  Any Webz API call is intentionally handed to
    the operator; local artifacts are served here so the Studio page can render
    the narrative without a network dependency.
    """
    store = WebzStore()
    previous = store.list_scans(limit=1)
    latest_previous = previous[0] if previous else None
    now = _now_iso()

    reviews = load_reviews()

    # Per-country aggregation, the basis for per-market volume.
    country_stats: Dict[str, Dict[str, Any]] = {}
    for review in reviews:
        country = review.country or "unknown"
        entry = country_stats.setdefault(
            country,
            {"reviews": 0, "reviewers": 0, "domains": set(), "languages": set(), "published": None, "crawled": None},
        )
        entry["reviews"] += 1
        if review.reviewers_count:
            entry["reviewers"] += review.reviewers_count
        if review.item.get("site"):
            entry["domains"].add(review.item["site"])
        if review.language:
            entry["languages"].add(review.language)
        if review.published and (entry["published"] is None or review.published > entry["published"]):
            entry["published"] = review.published
        if review.crawled and (entry["crawled"] is None or review.crawled > entry["crawled"]):
            entry["crawled"] = review.crawled

    # Source domains: top 10 by review count.
    domain_stats: Dict[str, Dict[str, Any]] = {}
    for review in reviews:
        domain = review.item.get("site") or review.item.get("site_full") or "unknown"
        entry = domain_stats.setdefault(domain, {"reviews": 0, "reviewers": 0, "countries": set(), "languages": set(), "published": None, "crawled": None})
        entry["reviews"] += 1
        if review.reviewers_count:
            entry["reviewers"] += review.reviewers_count
        if review.country:
            entry["countries"].add(review.country)
        if review.language:
            entry["languages"].add(review.language)
        if review.published and (entry["published"] is None or review.published > entry["published"]):
            entry["published"] = review.published
        if review.crawled and (entry["crawled"] is None or review.crawled > entry["crawled"]):
            entry["crawled"] = review.crawled

    def _sorted_domains() -> List[Dict[str, Any]]:
        rows = []
        for domain, stat in domain_stats.items():
            days = _days_since(stat["crawled"])
            fresh = None if days is None else round(days, 1)
            rows.append(
                {
                    "domain": domain,
                    "reviews": stat["reviews"],
                    "reviewers": stat["reviewers"],
                    "countries": sorted(stat["countries"]),
                    "languages": sorted(stat["languages"]),
                    "freshness_days": fresh,
                }
            )
        rows.sort(key=lambda row: row["reviews"], reverse=True)
        return rows[:10]

    def _language_density(markets: List[Dict[str, Any]]) -> float:
        if not markets:
            return 0.0
        density_values = [
            language_density_score(m.get("languages", []))
            for m in markets
            if isinstance(m.get("languages"), list)
        ]
        return round(sum(density_values) / len(density_values), 2) if density_values else 0.5

    market_rows = []
    for country, stat in sorted(country_stats.items()):
        market_rows.append(
            {
                "country": country,
                "reviews": stat["reviews"],
                "reviewers": stat["reviewers"],
                "languages": sorted(stat["languages"]),
                "languages_count": len(stat["languages"]),
                "domain_count": len(stat["domains"]),
                "freshness_days": round(_days_since(stat["crawled"]) or 0.0, 1),
            }
        )

    # Recency and freshness summary.
    freshness_rows = []
    for review in reviews:
        for candidate in (review.published, review.crawled):
            days = _days_since(candidate)
            if days is not None:
                freshness_rows.append(days)
    min_freshness = round(min(freshness_rows), 1) if freshness_rows else None
    max_freshness = round(max(freshness_rows), 1) if freshness_rows else None

    # Language density per market.
    language_density = _language_density(market_rows)

    # Delta from previous scan: count differences for each country and total.
    deltas = _delta_from_previous(previous, len(reviews))

    bundle: Dict[str, Any] = {
        "generated_at": now,
        "market_review_volume": market_rows,
        "top_sources": _sorted_domains(),
        "language_density": language_density,
        "freshness": {
            "min_days": min_freshness,
            "max_days": max_freshness,
            "span_days": round((max_freshness or 0) - (min_freshness or 0), 1) if min_freshness is not None and max_freshness is not None else None,
        },
        "total_reviews": len(reviews),
        "review_count_score": round(review_count_score(len(reviews)) * 100.0, 1),
        "reviewer_count_score": round(reviewer_count_score(sum(r.reviewers_count or 0 for r in reviews)) * 100.0, 1),
        "language_density_score": language_density,
        "deltas": deltas,
        "summary": {
            "total_reviews": len(reviews),
            "total_reviewers": sum(r.reviewers_count or 0 for r in reviews),
            "countries": len(country_stats),
            "domains": len(domain_stats),
            "languages": len({r.language for r in reviews}),
            "latest_review_crawled": max((_parse_iso(r.crawled) for r in reviews if r.crawled), default=None),
        },
    }

    # Persist the scan for delta comparison.
    store.save_scan(bundle, now)

    return bundle


def _delta_from_previous(previous: List[Dict[str, Any]], current_total: int) -> Dict[str, Any]:
    """Compare the latest previous scan with the current one."""
    if not previous:
        return {"previous_scan": None, "delta": None, "note": "No previous scan to compare against."}
    previous_total = previous[0].get("total_reviews")
    previous_markets = previous[0].get("market_review_volume", [])
    current_markets = {m["country"]: m["reviews"] for m in _load_bundle(previous[0]).get("market_review_volume", [])}

    delta_by_country = {}
    for country in set(list(current_markets.keys()) + [m["country"] for m in previous_markets]):
        prev = current_markets.get(country, 0) if isinstance(current_markets.get(country), int) else None
        cur = next((m["reviews"] for m in previous_markets if m.get("country") == country), 0)
        if prev is not None and cur is not None and cur != prev:
            delta_by_country[country] = cur - prev

    return {
        "previous_scan": previous[0].get("generated_at"),
        "previous_total_reviews": previous_total,
        "current_total_reviews": current_total,
        "delta": current_total - (previous_total or 0),
        "delta_by_country": delta_by_country,
        "note": ("Reviews grew" if (current_total or 0) > (previous_total or 0) else "Reviews declined") if previous_total is not None and current_total is not None else None,
    }


def _load_bundle(previous: Dict[str, Any]) -> Dict[str, Any]:
    payload = previous.get("bundle")
    if isinstance(payload, str):
        try:
            return json.loads(payload)
        except Exception:
            return {}
    return payload if isinstance(payload, dict) else {}
