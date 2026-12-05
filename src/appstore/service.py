"""App Store measurement service: tracking, board, and creation-flow integration."""
from __future__ import annotations

import asyncio
import copy
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.appstore.demand import creation_decision
from src.appstore.scoring import (
    STOPWORDS,
    _SIBLING_WORDS,
    difficulty,
    market_density,
    market_opportunity,
    relevance,
    verdict,
    volume,
)
from src.appstore.store import AppStoreStore, appstore_store
from src.data.appstore import (
    AppStoreClient,
    AppStoreError,
    BlockedError,
    OfflineError,
    STOREFRONTS_BY_CODE,
    normalize_text,
    parse_app_id,
    require_storefront,
)

logger = logging.getLogger(__name__)

MAX_CHECK_PAIRS = 40

# Cold-scan budget: every pair is one live App Store search. The radar used to
# spend up to 30 paced searches (~1/s) on a first scan, so it took a minute
# before the day's cache existed. A handful of pairs per market, fetched
# concurrently, answers the same question in seconds; later scans widen the
# day's measurements as they reuse them.
MAX_SCAN_SEARCHES = 12
DEFAULT_SCAN_PHRASES = 3
DEFAULT_SCAN_STOREFRONTS: Tuple[str, ...] = ("us", "de")
SEARCH_CONCURRENCY = 3

# Whole-scan memory cache: an identical scan inside this window is answered
# from the payload already built, above the durable per-day SERP measurements.
_SCAN_CACHE_TTL_SECONDS = 600.0
_SCAN_CACHE_MAX_ENTRIES = 32
_SCAN_CACHE: Dict[Tuple[Any, ...], Tuple[float, Dict[str, Any]]] = {}


def _scan_cache_get(key: Tuple[Any, ...]) -> Optional[Dict[str, Any]]:
    entry = _SCAN_CACHE.get(key)
    if entry is None:
        return None
    stored_at, payload = entry
    if time.monotonic() - stored_at > _SCAN_CACHE_TTL_SECONDS:
        _SCAN_CACHE.pop(key, None)
        return None
    return payload


def _scan_cache_put(key: Tuple[Any, ...], payload: Dict[str, Any]) -> None:
    if len(_SCAN_CACHE) >= _SCAN_CACHE_MAX_ENTRIES:
        _SCAN_CACHE.pop(next(iter(_SCAN_CACHE)), None)
    _SCAN_CACHE[key] = (time.monotonic(), payload)


def _served_from(cached_pairs: int, searched_pairs: int) -> str:
    """Where a scan's measurements came from, for the chat and radar page."""
    if searched_pairs and cached_pairs:
        return "mixed"
    if cached_pairs:
        return "cache"
    return "live"


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AppStoreService:
    """Runs on-demand checks and assembles board/term views for one user."""

    def __init__(self, store: Optional[AppStoreStore] = None, client: Optional[AppStoreClient] = None):
        self.store = store or appstore_store
        self.client = client or AppStoreClient()

    # ------------------------------------------------------------------- apps
    async def add_app(
        self,
        user_id: str,
        raw: str,
        *,
        kind: str = "competitor",
        markets: Optional[Sequence[str]] = None,
    ) -> Dict[str, Any]:
        app_id = parse_app_id(raw)
        chosen = [code.lower() for code in (markets or ["us"]) if code.lower() in STOREFRONTS_BY_CODE]
        if not chosen:
            raise ValueError("Choose at least one supported App Store market.")
        lookup_country = chosen[0]
        found = await self.client.lookup([app_id], lookup_country)
        summary = found.get(app_id)
        if summary is None:
            raise AppStoreError(f"App {app_id} is not visible in the {lookup_country} storefront.")
        if kind not in {"mine", "competitor", "brainstorm"}:
            raise ValueError("kind must be mine, competitor or brainstorm")
        return self.store.add_app(
            user_id,
            app_id,
            summary.name,
            developer=summary.developer,
            icon_url=summary.icon_url,
            store_url=summary.store_url,
            genre=summary.genre,
            kind=kind,
            markets=chosen,
        )

    def list_apps(self, user_id: str) -> List[Dict[str, Any]]:
        return self.store.list_apps(user_id)

    # ------------------------------------------------------------------ terms
    def add_term(
        self,
        user_id: str,
        app_id: str,
        storefront: str,
        text: str,
        *,
        concept_label: Optional[str] = None,
    ) -> Dict[str, Any]:
        app = self._require_app(user_id, app_id)
        if storefront.lower() not in app["markets"]:
            raise ValueError(f"Add '{storefront}' to this app's markets before tracking terms there.")
        require_storefront(storefront)
        phrase = " ".join((text or "").split())
        if not phrase:
            raise ValueError("A phrase is required.")
        concept_id = None
        existing_terms = self.store.list_terms(user_id, app_id)
        if not existing_terms:
            concept = self.store.add_concept(user_id, app_id, concept_label or phrase)
            concept_id = concept["id"]
        else:
            concept = self.store.list_concepts(user_id, app_id)
            concept_id = concept[0]["id"] if concept else None
        term = self.store.add_term(user_id, app_id, storefront, phrase, concept_id=concept_id)
        return term

    # ------------------------------------------------------------------ check
    async def run_check(
        self,
        user_id: str,
        app_id: str,
        *,
        force: bool = False,
        max_pairs: int = MAX_CHECK_PAIRS,
    ) -> Dict[str, Any]:
        app = self._require_app(user_id, app_id)
        terms = [term for term in self.store.list_terms(user_id, app_id) if not term["hidden"]]
        markets = app["markets"]
        primary = markets[0] if markets else "us"
        pairs: List[Tuple[str, str]] = []
        seen: set[Tuple[str, str]] = set()

        def add_pairs(items, filter_fn=None):
            for item in items:
                storefront = item["storefront"]
                key = (item["text"], storefront)
                if key in seen:
                    continue
                if filter_fn and not filter_fn(item):
                    continue
                seen.add(key)
                pairs.append(key)

        add_pairs([t for t in terms if t["storefront"] == primary])
        add_pairs([t for t in terms if t["source"] == "asc"])
        add_pairs(terms)

        today = _today()
        checked = 0
        skipped = 0
        failed: List[Dict[str, str]] = []
        stopped: Optional[str] = None

        for text, storefront in pairs:
            if checked >= max(1, min(max_pairs, MAX_CHECK_PAIRS)):
                break
            if not force and self.store.serp_for_day(user_id, text, storefront, today):
                skipped += 1
                continue
            try:
                outcome = await self.client.search(text, storefront)
            except (BlockedError, OfflineError) as exc:
                stopped = str(exc)
                self.store.log_fetch(user_id, text, storefront, ok=False, error=str(exc))
                break
            except AppStoreError as exc:
                failed.append({"text": text, "storefront": storefront, "error": str(exc)})
                self.store.log_fetch(user_id, text, storefront, ok=False, error=str(exc))
                continue

            language = require_storefront(storefront).language
            scores = [
                relevance(text, summary.name, summary.subtitle, language)
                for summary in outcome.top
            ]
            hint_depth = self.store.hint_depth(user_id, text, storefront)
            demand = volume(scores, hint_depth)
            density = self._density(user_id, storefront, today)
            diff = difficulty([summary.rating_count for summary in outcome.top[:10]], density)
            rank = outcome.rank_of(app_id)
            self.store.save_serp(
                user_id,
                text,
                storefront,
                today,
                result_ids=outcome.result_ids,
                top=[summary.as_dict() for summary in outcome.top],
                difficulty=diff,
                volume=float(demand["score"]),
                volume_parts=demand,
                density=density,
                rank=rank,
            )
            self.store.log_fetch(
                user_id,
                text,
                storefront,
                ok=True,
                results=len(outcome.result_ids),
                details=len(outcome.top),
            )
            checked += 1

        return {
            "app_id": app_id,
            "day": today,
            "pairs_planned": len(pairs),
            "pairs_checked": checked,
            "pairs_skipped_today": skipped,
            "pairs_failed": failed,
            "stopped": stopped,
        }

    # ------------------------------------------------------------------ board
    def board(self, user_id: str, app_id: str) -> Dict[str, Any]:
        app = self._require_app(user_id, app_id)
        concepts = self.store.list_concepts(user_id, app_id)
        terms = self.store.list_terms(user_id, app_id)
        markets = [self._market(code) for code in app["markets"]]

        rows: List[Dict[str, Any]] = []
        for concept in concepts:
            concept_terms = [term for term in terms if term["concept_id"] == concept["id"]]
            cells: Dict[str, Any] = {}
            for market in markets:
                code = market["code"]
                term = next((item for item in concept_terms if item["storefront"] == code), None)
                if term is None:
                    cells[code] = {"text": None, "checked": False, "verdict": "unchecked"}
                    continue
                cells[code] = self._cell(user_id, app_id, term)
            rows.append(
                {
                    "concept_id": concept["id"],
                    "label": concept["label"],
                    "tier": concept["tier"],
                    "cells": cells,
                }
            )

        unassigned = [term for term in terms if not term["concept_id"]]
        if unassigned:
            cells = {market["code"]: {"text": None, "checked": False, "verdict": "unchecked"} for market in markets}
            for term in unassigned:
                cells[term["storefront"]] = self._cell(user_id, app_id, term)
            rows.append({"concept_id": None, "label": "Unassigned", "tier": "core", "cells": cells})

        return {
            "app": app,
            "markets": markets,
            "rows": rows,
            "tracked_pairs": len([term for term in terms if not term["hidden"]]),
        }

    def term_detail(self, user_id: str, app_id: str, text: str, storefront: str) -> Dict[str, Any]:
        app = self._require_app(user_id, app_id)
        term = self.store.get_term(user_id, app_id, storefront, text)
        latest = self.store.latest_serp(user_id, text, storefront)
        history = self.store.serp_history(user_id, text, storefront)
        market = self._market(storefront)

        if latest is None:
            return {
                "app_id": app_id,
                "text": text,
                "storefront": market,
                "checked": False,
                "verdict": "unchecked",
                "rank": None,
                "volume": None,
                "difficulty": None,
                "hint_depth": self.store.hint_depth(user_id, text, storefront),
                "top": [],
                "history": [],
                "in_listing": None,
                "hidden": bool(term and term["hidden"]),
            }

        return {
            "app_id": app_id,
            "text": text,
            "storefront": market,
            "checked": True,
            "verdict": verdict(
                checked=True,
                volume_score=latest["volume"],
                difficulty_score=latest["difficulty"],
                rank=latest["rank"],
            ),
            "rank": latest["rank"],
            "volume": latest["volume"],
            "volume_parts": latest["volume_parts"],
            "difficulty": latest["difficulty"],
            "density": latest["density"],
            "checked_at": latest["checked_at"],
            "hint_depth": self.store.hint_depth(user_id, text, storefront),
            "top": latest["top"][:10],
            "history": [{"day": row["day"], "rank": row["rank"]} for row in history],
            "in_listing": None,
            "hidden": bool(term and term["hidden"]),
        }

    # ------------------------------------------------- creation-flow support
    async def query_market(
        self,
        user_id: str,
        query: str,
        storefronts: Optional[Sequence[str]] = None,
        *,
        related_limit: int = 3,
    ) -> Dict[str, Any]:
        """Measure a free-text query in App Store markets and attach catalog hits.

        The retrieval pipeline still recommends digital products; this adds the
        App Store's own demand/difficulty evidence for the same query so the
        create flow can show "is anyone searching for this?" before a product
        is drafted.
        """
        phrase = " ".join((query or "").split())
        if not phrase:
            raise ValueError("A query is required.")
        markets = [code.lower() for code in (storefronts or ["us"]) if code.lower() in STOREFRONTS_BY_CODE][:4]
        if not markets:
            raise ValueError("Choose at least one supported App Store market.")

        results: List[Dict[str, Any]] = []
        errors: List[Dict[str, str]] = []
        for code in markets:
            try:
                outcome = await self.client.search(phrase, code)
            except BlockedError as exc:
                errors.append({"storefront": code, "error": str(exc)})
                break
            except AppStoreError as exc:
                errors.append({"storefront": code, "error": str(exc)})
                continue
            language = require_storefront(code).language
            scores = [relevance(phrase, app.name, app.subtitle, language) for app in outcome.top]
            demand = volume(scores, self.store.hint_depth(user_id, phrase, code))
            diff = difficulty([app.rating_count for app in outcome.top[:10]], 1.0)
            results.append(
                {
                    "storefront": self._market(code),
                    "volume": demand["score"],
                    "volume_parts": demand,
                    "difficulty": diff,
                    "top": [app.as_dict() for app in outcome.top[:5]],
                    "result_count": len(outcome.result_ids),
                }
            )
            self.store.log_fetch(
                user_id, phrase, code, ok=True,
                results=len(outcome.result_ids), details=len(outcome.top),
            )

        related: List[Dict[str, Any]] = []
        try:
            from src.models.query import UserQuery
            from src.retrieval.hybrid_retriever import HybridRetriever

            retriever = HybridRetriever()
            candidates = await retriever.retrieve(UserQuery(raw_query=phrase, top_k=related_limit))
            related = [
                {
                    "id": product.id,
                    "name": product.name,
                    "category": product.category.value,
                    "pricing": product.pricing.model.value,
                    "source_url": product.source_url,
                    "score": round(score, 4),
                }
                for product, score in candidates
            ]
        except Exception:  # noqa: BLE001 - market data must survive retrieval issues
            logger.exception("Retrieval pipeline lookup failed for App Store query")

        return {
            "query": phrase,
            "normalized": normalize_text(phrase),
            "markets": results,
            "errors": errors,
            "decision": creation_decision(results),
            "related_products": related,
            "note": (
                "Volume is an estimate from how many top apps target the phrase and how "
                "early Apple suggests it; Apple does not publish search volume."
            ),
        }

    # --------------------------------------------------- cross-market scan
    async def scan_opportunities(
        self,
        user_id: str,
        categories: Sequence[str],
        *,
        storefronts: Sequence[str] = DEFAULT_SCAN_STOREFRONTS,
        max_phrases_per_market: int = DEFAULT_SCAN_PHRASES,
        max_searches: int = MAX_SCAN_SEARCHES,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Find underserved app categories and keywords across markets.

        This is the radar: it runs one search per category in each storefront,
        aggregates the demand/difficulty/density measurements, scores every
        phrase-per-market combination with :func:`market_opportunity`, and
        persists the top results as cross-market opportunities. The caller
        (StudioPage) uses the score, verdict and rationale to decide where to
        build, not which product to buy.

        ``categories`` is a free-text list of candidate themes. Each is split
        into single words and broad phrases so a category like "health" can
        match "health app", "healthcare", "medicine", "fitness", etc. The
        same invoke path also returns the category's own decision so the UI
        can show whether the category is worth prioritizing.
        """
        from src.appstore.scoring import normalize_text, relevance

        started = time.perf_counter()

        normalize = lambda text: normalize_text(text)
        phraser = lambda text: " ".join((text or "").split())

        if not categories:
            raise ValueError("At least one category is required.")
        if not storefronts:
            raise ValueError("At least one storefront is required.")

        # Canonical market order: us first (the reference point for density),
        # then the rest in a stable order so the ranking is deterministic.
        market_order: List[str] = []
        for code in ("us",) + tuple(storefronts):
            normalized_code = code.lower()
            if normalized_code in STOREFRONTS_BY_CODE and normalized_code not in market_order:
                market_order.append(normalized_code)
        if not market_order:
            raise ValueError("Choose at least one supported App Store market.")

        category_results: Dict[str, List[Dict[str, Any]]] = {}
        scan_errors: Dict[str, List[Dict[str, str]]] = {}
        measured_rows: List[Dict[str, Any]] = []
        today = _today()
        cached_pairs = 0
        searched_pairs = 0
        planned_pairs = 0

        scannable = [
            category
            for category in categories
            if [w for w in normalize(category).split() if w not in STOPWORDS and len(w) > 2]
        ]
        cells = max(1, len(scannable) * len(market_order))
        budget = max(1, int(max_searches))
        phrases_per_cell = max(1, min(max_phrases_per_market, budget // cells))

        # Answer an identical scan from the payload already built, before any
        # SERP lookup, scoring or persistence work happens again.
        scan_key = (
            user_id,
            tuple(categories),
            tuple(market_order),
            phrases_per_cell,
            budget,
            today,
        )
        # ``force`` skips both cache layers so a stale answer can be replaced.
        cached_scan = None if force else _scan_cache_get(scan_key)
        if cached_scan is not None:
            hit = copy.deepcopy(cached_scan)
            cache = dict(hit.get("cache") or {})
            cache.update(
                {
                    "served_from": "memory",
                    "pairs_cached": int(cache.get("pairs_total") or 0),
                    "pairs_searched": 0,
                    "memory_hit": True,
                }
            )
            hit["cache"] = cache
            hit["elapsed_ms"] = round((time.perf_counter() - started) * 1000)
            return hit

        # Density is a per-storefront ratio, so measure it once instead of once
        # per phrase, then reuse it for every row of that market.
        densities = {code: self._density(user_id, code, today) for code in market_order}

        for category in categories:
            normalized = normalize(category)
            words = [w for w in normalized.split() if w not in STOPWORDS and len(w) > 2]
            if not words:
                continue

            # Build the search phrases: the full category plus each broad
            # n-gram up to three words, so one category can hit many phrases
            # (e.g. "health" -> "health", "health app", "healthcare", "health care", "healthy", etc.).
            phrases: List[str] = []
            if len(words) == 1:
                phrases.append(words[0])
                # Broad single-word categories also get sibling words (fitness,
                # healthcare, medical, wellness, diet, nutrition, ...).
                for sibling in _SIBLING_WORDS.get(words[0], []):
                    phrases.append(sibling)
            else:
                # Full phrase, then sliding windows of 2 and 3 words.
                phrases.append(normalized)
                for i in range(len(words) - 1):
                    phrases.append(" ".join(words[i:i + 2]))
                for i in range(len(words) - 2):
                    phrases.append(" ".join(words[i:i + 3]))

            # Deduplicate and keep the most relevant phrases first.
            seen: set[str] = set()
            ordered_phrases: List[str] = []
            for phrase in phrases:
                key = normalize(phrase)
                if key not in seen:
                    seen.add(key)
                    ordered_phrases.append(phrase)
            phrases = ordered_phrases[:phrases_per_cell]

            # Cache first: reuse today's measurement for the same phrase and
            # storefront, then ask Apple for the rest in one concurrent batch.
            order = {code: index for index, code in enumerate(market_order)}
            measurements: List[Dict[str, Any]] = []
            pending: List[Tuple[str, str]] = []
            errors: List[Dict[str, str]] = []
            for code in market_order:
                if planned_pairs >= budget:
                    break
                for phrase in phrases:
                    # The budget is a hard cap on the pairs this scan looks at,
                    # so a wide category list cannot fetch past max_searches.
                    if planned_pairs >= budget:
                        break
                    planned_pairs += 1
                    stored = (
                        None
                        if force
                        else self.store.serp_for_day(user_id, phrase, code, today)
                    )
                    if stored is None:
                        pending.append((code, phrase))
                        continue
                    cached_pairs += 1
                    measurements.append(
                        {
                            "code": code,
                            "phrase": phrase,
                            "volume": stored.get("volume"),
                            "difficulty": stored.get("difficulty"),
                            "density": stored.get("density") or 1.0,
                            "checked_at": stored.get("checked_at") or _now(),
                        }
                    )

            outcomes = await self._search_pairs(pending) if pending else []
            for (code, phrase), outcome in zip(pending, outcomes):
                if isinstance(outcome, BaseException):
                    errors.append({"storefront": code, "error": str(outcome)})
                    self.store.log_fetch(user_id, phrase, code, ok=False, error=str(outcome))
                    continue
                searched_pairs += 1

                language = require_storefront(code).language
                scores = [relevance(phrase, app.name, app.subtitle, language) for app in outcome.top]
                demand = volume(scores, self.store.hint_depth(user_id, phrase, code))
                diff = difficulty([app.rating_count for app in outcome.top[:10]], 1.0)
                density = densities.get(code, 1.0)

                measurements.append(
                    {
                        "code": code,
                        "phrase": phrase,
                        "volume": demand["score"],
                        "difficulty": diff,
                        "density": density,
                        "checked_at": _now(),
                    }
                )
                # Persist the measurement so this scan (and the term board)
                # can be reused later today without another network call.
                self.store.save_serp(
                    user_id,
                    phrase,
                    code,
                    today,
                    result_ids=outcome.result_ids,
                    top=[summary.as_dict() for summary in outcome.top],
                    difficulty=diff,
                    volume=float(demand["score"]),
                    volume_parts=demand,
                    density=density,
                    rank=None,
                )
                self.store.log_fetch(
                    user_id, phrase, code, ok=True,
                    results=len(outcome.result_ids), details=len(outcome.top),
                )

            # Stable order keeps the ranking deterministic even though the
            # searches finished out of order.
            measurements.sort(
                key=lambda row: (order.get(row["code"], 99), phrases.index(row["phrase"]))
            )
            market_rows: List[Dict[str, Any]] = [
                {
                    "storefront": self._market(row["code"]),
                    "text": row["phrase"],
                    "volume": row["volume"],
                    "difficulty": row["difficulty"],
                    "density": row["density"],
                    "rank": None,
                    "checked_at": row["checked_at"],
                }
                for row in measurements
            ]

            measured_rows.extend(market_rows)
            if market_rows:
                category_results[normalized] = market_rows
                category_results[normalized + "_decision"] = creation_decision(market_rows)
            else:
                category_results[normalized] = []
                category_results[normalized + "_decision"] = creation_decision([])
                scan_errors[normalized] = errors

        # Flatten into one ranked opportunity list across all categories and
        # markets, then persist the top results so the UI can show them without
        # re-running the network calls.
        all_items: List[Dict[str, Any]] = []
        for category, rows in category_results.items():
            if not rows:
                continue
            if category.endswith("_decision"):
                continue
            decision = category_results.get(category + "_decision", {})
            items = market_scan(market_order, rows)
            for item in items:
                item["category"] = category
                item["decision"] = decision.get("decision")
                item["demand_score"] = decision.get("demand_score")
                item["reason"] = decision.get("reason")
                all_items.append(item)
                self.store.save_opportunity(
                    user_id,
                    category=category,
                    keyword=item.get("phrase", ""),
                    storefront=item["storefront"]["code"],
                    volume=item.get("demand_score"),
                    difficulty=item.get("difficulty_score"),
                    density=item.get("density"),
                    opportunity=item.get("opportunity"),
                    score=item.get("score", 0.0),
                )

        all_items.sort(key=lambda x: x.get("score", 0.0), reverse=True)

        # The best category by decision: priority categories (promising) ranked
        # by their aggregate demand score, then novices by measured demand.
        by_decision: Dict[str, List[Dict[str, Any]]] = {}
        for item in all_items:
            decision = item.get("decision") or "uncertain"
            by_decision.setdefault(decision, []).append(item)

        # Merge decisions into the top-N items for the UI.
        top: List[Dict[str, Any]] = []
        for item in all_items[:20]:
            top.append({
                **item,
                "decision": item.get("decision"),
                "demand_score": item.get("demand_score"),
                "reason": item.get("reason"),
            })

        payload = {
            "categories": categories,
            "storefronts": market_order,
            "top": top,
            "by_decision": by_decision,
            "errors": scan_errors,
            "latency": _opportunity_latency("", measured_rows),
            "elapsed_ms": round((time.perf_counter() - started) * 1000),
            "cache": {
                "day": today,
                "pairs_total": cached_pairs + searched_pairs,
                "pairs_cached": cached_pairs,
                "pairs_searched": searched_pairs,
                "served_from": _served_from(cached_pairs, searched_pairs),
                "memory_hit": False,
                "forced": force,
                "ttl_seconds": int(_SCAN_CACHE_TTL_SECONDS),
                "concurrency": SEARCH_CONCURRENCY,
            },
            "note": (
                "Scores measure demand and competitive pressure, not a specific product. "
                "A 'promising' category with low difficulty means there is room to build "
                "something the local App Store does not already own. "
                "Volume is an estimate from how many top apps target the phrase and how "
                "early Apple suggests it; Apple does not publish search volume."
            ),
        }
        _scan_cache_put(scan_key, payload)
        return payload

    async def _search_pairs(self, pairs: Sequence[Tuple[str, str]]) -> List[Any]:
        """Search ``(storefront, phrase)`` pairs concurrently.

        The client's batch path divides the shared pacer's search gap so a cold
        scan runs a few searches side by side instead of one paced second per
        pair. Test doubles without that path fall back to ``gather``.
        """
        if not pairs:
            return []
        many = getattr(self.client, "search_many", None)
        if callable(many):
            return list(await many([(phrase, code) for code, phrase in pairs]))
        return list(
            await asyncio.gather(
                *(self.client.search(phrase, code) for code, phrase in pairs),
                return_exceptions=True,
            )
        )

    def _density(self, user_id: str, storefront: str, day: str) -> float:
        """Median local/US rating ratio across apps measured in both markets."""
        if storefront == "us":
            return 1.0
        local_rows = self.store.serp_rows_for_day(user_id, storefront, day)
        us_rows = self.store.serp_rows_for_day(user_id, "us", day)
        if not local_rows or not us_rows:
            return 1.0
        us_ratings: Dict[str, int] = {}
        for row in us_rows:
            for app in row["top"]:
                ratings = app.get("rating_count")
                if ratings is not None:
                    us_ratings[str(app.get("id"))] = int(ratings)
        ratios: List[float] = []
        for row in local_rows:
            for app in row["top"]:
                app_id = str(app.get("id"))
                us_count = us_ratings.get(app_id)
                local_count = app.get("rating_count")
                if us_count is None or us_count < 100 or local_count is None:
                    continue
                ratios.append((int(local_count) + 1) / (us_count + 1))
        return market_density(ratios)

    # ---------------------------------------------------------------- helpers
    def _require_app(self, user_id: str, app_id: str) -> Dict[str, Any]:
        app = self.store.get_app(user_id, app_id)
        if app is None:
            raise KeyError(f"App {app_id} is not tracked by this user.")
        return app

    def _market(self, code: str) -> Dict[str, Any]:
        storefront = STOREFRONTS_BY_CODE.get(code.lower())
        if storefront is None:
            return {"code": code.lower(), "name": code.upper(), "language": "en-US", "flag": ""}
        return {
            "code": storefront.code,
            "name": storefront.name,
            "language": storefront.language,
            "flag": storefront.flag,
        }

    def _cell(self, user_id: str, app_id: str, term: Dict[str, Any]) -> Dict[str, Any]:
        latest = self.store.latest_serp(user_id, term["text"], term["storefront"])
        base = {
            "term_id": term["id"],
            "text": term["text"],
            "hidden": term["hidden"],
            "checked": latest is not None,
            "in_listing": None,
        }
        if latest is None:
            return {**base, "verdict": "unchecked", "rank": None, "volume": None, "difficulty": None}
        return {
            **base,
            "verdict": verdict(
                checked=True,
                volume_score=latest["volume"],
                difficulty_score=latest["difficulty"],
                rank=latest["rank"],
            ),
            "rank": latest["rank"],
            "volume": latest["volume"],
            "difficulty": latest["difficulty"],
            "density": latest["density"],
            "checked_at": latest["checked_at"],
        }

    def _density(self, user_id: str, storefront: str, day: str) -> float:
        """Median local/US rating ratio across apps measured in both markets."""
        if storefront == "us":
            return 1.0
        local_rows = self.store.serp_rows_for_day(user_id, storefront, day)
        us_rows = self.store.serp_rows_for_day(user_id, "us", day)
        if not local_rows or not us_rows:
            return 1.0
        us_ratings: Dict[str, int] = {}
        for row in us_rows:
            for app in row["top"]:
                ratings = app.get("rating_count")
                if ratings is not None:
                    us_ratings[str(app.get("id"))] = int(ratings)
        ratios: List[float] = []
        for row in local_rows:
            for app in row["top"]:
                app_id = str(app.get("id"))
                us_count = us_ratings.get(app_id)
                local_count = app.get("rating_count")
                if us_count is None or us_count < 100 or local_count is None:
                    continue
                ratios.append((int(local_count) + 1) / (us_count + 1))
        return market_density(ratios)



MAX_CHECK_PAIRS = 40


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _opportunity_latency(normalized: str, markets: Sequence[Dict[str, Any]]) -> Optional[str]:
    """Return the oldest freshness marker for a category scan."""
    if not markets:
        return None
    days = []
    for row in markets:
        if row.get("checked_at"):
            try:
                days.append((datetime.now(timezone.utc) - datetime.fromisoformat(row["checked_at"])).total_seconds() / 86400.0)
            except Exception:
                continue
    if not days:
        return None
    return f"{round(min(days), 1)} days ago"


def market_scan(sequence: Sequence[Dict[str, Any]], rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Turn raw measurement rows into one ranking of market opportunities.

    ``sequence`` is the canonical order of market codes; ``rows`` is each
    market's per-phrase measurement. The result is a list of ranked items,
    one per phrase, so the same invoke path can be reused for a category scan.
    """
    ordered: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        code = row["storefront"]["code"]
        previous = ordered.get(code)
        # Keep the strongest phrase measured for each market instead of the
        # last one, so a scan with several phrases per market ranks the best.
        if previous is None or (row.get("volume") or 0.0) > (previous.get("volume") or 0.0):
            ordered[code] = row
    results: List[Dict[str, Any]] = []
    for code in sequence:
        row = ordered.get(code)
        if row is None:
            continue
        market = row["storefront"]
        opp = market_opportunity(
            volume_score=row.get("volume"),
            difficulty_score=row.get("difficulty"),
            density=row.get("density"),
            rank=row.get("rank"),
        )
        opp["phrase"] = row.get("text")
        opp["storefront"] = market
        results.append(opp)
    results.sort(key=lambda x: x["score"], reverse=True)
    return results


appstore_service = AppStoreService()




