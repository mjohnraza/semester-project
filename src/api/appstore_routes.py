"""App Store market intelligence API.

Mutations and measurements belong to the single local user; no endpoint
accepts a client-supplied owner id. Checks run on demand (no scheduler), behind
the same per-client throttle as other outbound endpoints.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from src.appstore.service import AppStoreService, appstore_service
from src.api.identity import LOCAL_USER_ID
from src.api.rate_limit import SlidingWindowRateLimiter, client_key
from src.config import settings
from src.data.appstore import (
    AppStoreError,
    BlockedError,
    OfflineError,
    storefront_catalog,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/appstore", tags=["appstore"])

_APPSTORE_LIMITER = SlidingWindowRateLimiter(settings.crawl_rate_limit_per_minute, 60.0)


def _service() -> AppStoreService:
    return appstore_service


def _throttle(request: Request) -> None:
    key = client_key(request)
    _APPSTORE_LIMITER.check(key)


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, BlockedError):
        return HTTPException(
            status_code=429,
            detail={
                "error": "app_store_rate_limited",
                "message": "The App Store is rate-limiting this machine. Try again in a few minutes.",
            },
        )
    if isinstance(exc, OfflineError):
        return HTTPException(
            status_code=503,
            detail={"error": "offline", "message": str(exc)},
        )
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail={"error": "not_found", "message": str(exc)})
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail={"error": "invalid_request", "message": str(exc)})
    if isinstance(exc, AppStoreError):
        return HTTPException(status_code=502, detail={"error": "app_store_error", "message": str(exc)})
    logger.exception("App Store request failed")
    return HTTPException(status_code=500, detail={"error": "internal_error"})


class AppCreate(BaseModel):
    input: str = Field(..., description="App Store id, apps.apple.com URL, or ?id= URL")
    kind: str = Field(default="competitor", pattern="^(mine|competitor|brainstorm)$")
    markets: Optional[List[str]] = None


class TermCreate(BaseModel):
    app_id: str
    storefront: str
    text: str
    concept_label: Optional[str] = None


class CheckRequest(BaseModel):
    app_id: str
    force: bool = False
    max_pairs: int = Field(default=15, ge=1, le=40)


class MarketQuery(BaseModel):
    query: str
    storefronts: Optional[List[str]] = None


@router.get("/markets")
async def list_markets(
):
    """Supported storefronts with verified storefront/language ids."""
    return {"markets": storefront_catalog()}


@router.get("/apps")
async def list_tracked_apps(
):
    return {"apps": _service().list_apps(LOCAL_USER_ID)}


@router.post("/apps")
async def add_tracked_app(
    payload: AppCreate,
    request: Request,
):
    _throttle(request)
    try:
        app = await _service().add_app(
            LOCAL_USER_ID, payload.input, kind=payload.kind, markets=payload.markets
        )
    except Exception as exc:  # noqa: BLE001 - mapped to typed HTTP errors
        raise _error(exc) from exc
    return {"app": app}


@router.delete("/apps/{app_id}")
async def remove_tracked_app(
    app_id: str,
):
    from src.appstore.store import appstore_store

    removed = appstore_store.remove_app(LOCAL_USER_ID, app_id)
    if not removed:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    return {"removed": True, "app_id": app_id}


@router.get("/board")
async def get_board(
    app_id: str = Query(...),
):
    try:
        return _service().board(LOCAL_USER_ID, app_id)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc


@router.post("/terms")
async def add_term(
    payload: TermCreate,
):
    try:
        term = _service().add_term(
            LOCAL_USER_ID,
            payload.app_id,
            payload.storefront,
            payload.text,
            concept_label=payload.concept_label,
        )
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    return {"term": term}


@router.delete("/terms/{term_id}")
async def remove_term(
    term_id: str,
):
    from src.appstore.store import appstore_store

    removed = appstore_store.remove_term(LOCAL_USER_ID, term_id)
    if not removed:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    return {"removed": True, "term_id": term_id}


@router.post("/check")
async def run_check(
    payload: CheckRequest,
    request: Request,
):
    """Measure tracked phrases on demand; skips pairs already measured today."""
    _throttle(request)
    try:
        return await _service().run_check(
            LOCAL_USER_ID,
            payload.app_id,
            force=payload.force,
            max_pairs=payload.max_pairs,
        )
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc


@router.get("/term")
async def get_term(
    app_id: str = Query(...),
    text: str = Query(...),
    storefront: str = Query(...),
):
    try:
        return _service().term_detail(LOCAL_USER_ID, app_id, text, storefront)
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc


@router.post("/query")
async def query_market(
    payload: MarketQuery,
    request: Request,
):
    """App Store demand evidence for a query, plus related catalog recommendations."""
    _throttle(request)
    try:
        return await _service().query_market(
            LOCAL_USER_ID, payload.query, payload.storefronts
        )
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc


class OpportunityQuery(BaseModel):
    categories: List[str] = Field(..., description="Candidate themes to scan for underserved opportunities")
    storefronts: Optional[List[str]] = None
    # Three phrases per market keeps a cold scan at a handful of concurrent
    # searches; raise it explicitly when a wider sweep is worth the wait.
    max_phrases_per_market: int = Field(default=3, ge=1, le=100)
    # Ignore both cache layers and measure the market again.
    force: bool = False


@router.post("/opportunities")
async def scan_opportunities(
    payload: OpportunityQuery,
    request: Request,
):
    """Cross-market radar: find underserved app categories and keywords.

    Runs one search per category in each requested storefront (US and Germany by
    default), aggregates demand/difficulty/density measurements, scores every
    phrase-per-market combination with :func:`market_opportunity`, and returns
    a ranked list of opportunities with a verdict and rationale. The UI uses the
    score, verdict and reason to decide where to build, not which product to buy.
    """
    _throttle(request)
    try:
        categories = [c for c in payload.categories if c.strip()]
        storefronts = payload.storefronts or ["us", "de"]
        result = await _service().scan_opportunities(
            LOCAL_USER_ID,
            categories,
            storefronts=storefronts,
            max_phrases_per_market=payload.max_phrases_per_market,
            force=payload.force,
        )
        return {
            "categories": payload.categories,
            "storefronts": storefronts,
            "top": result["top"],
            "by_decision": result["by_decision"],
            "errors": result["errors"],
            "latency": result["latency"],
            "elapsed_ms": result.get("elapsed_ms"),
            "cache": result.get("cache"),
            "note": result["note"],
        }
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc


    # ---------------------------------------------------------------- helpers