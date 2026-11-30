"""App Store measurement service: tracking, board, and creation-flow integration."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.appstore.demand import creation_decision
from src.appstore.scoring import difficulty, market_density, relevance, verdict, volume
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


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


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


appstore_service = AppStoreService()
