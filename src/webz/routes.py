"""Webz analytics API: per-market review volume, top sources, language
density, freshness and delta-from-previous-scan.  Served as a separate FastAPI
router so the Studio page can call the analytics layer directly and it can feed
the existing opportunity scan and the review-to-opportunity narrative.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from src.auth.dependencies import require_scopes
from src.auth.rate_limit import SlidingWindowRateLimiter, client_key
from src.config import settings
from src.models.auth import AuthenticatedUser
from src.webz.market import scan as build_webz_scan

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/webz", tags=["webz"])

_WEBZ_LIMITER = SlidingWindowRateLimiter(settings.crawl_rate_limit_per_minute, 60.0)


class WebzScanQuery(BaseModel):
    markets: Optional[List[str]] = None
    limit_sources: int = Field(default=10, ge=1, le=50)


class WebzScanResponse(BaseModel):
    generated_at: str
    market_review_volume: List[Dict[str, object]]
    top_sources: List[Dict[str, object]]
    language_density: float
    freshness: Dict[str, object]
    total_reviews: int
    review_count_score: float
    reviewer_count_score: float
    language_density_score: float
    deltas: Dict[str, object]
    summary: Dict[str, object]
    note: str


def _webz_service() -> Dict[str, object]:
    return build_webz_scan()


def _error(exc: Exception) -> HTTPException:
    logger.exception("Webz analytics request failed")
    if isinstance(exc, ValueError):
        return HTTPException(status_code=422, detail={"error": "invalid_request", "message": str(exc)})
    if isinstance(exc, RuntimeError):
        return HTTPException(status_code=503, detail={"error": "unavailable", "message": str(exc)})
    return HTTPException(status_code=500, detail={"error": "internal_error"})


@router.post("/scan", response_model=WebzScanResponse)
async def webz_analytics_scan(
    payload: WebzScanQuery,
    request: Request,
    user: AuthenticatedUser = Depends(require_scopes("read:products")),
):
    """Per-market review volume, top sources, language density, freshness and
    delta from the previous scan.  Feeds opportunity_scan and the
    review-to-opportunity narrative on the Studio page."""
    _WEBZ_LIMITER.check(f"user:{user.user_id}")
    try:
        result = build_webz_scan()
    except Exception as exc:  # noqa: BLE001
        raise _error(exc) from exc
    return WebzScanResponse(
        generated_at=result["generated_at"],
        market_review_volume=result["market_review_volume"],
        top_sources=result["top_sources"],
        language_density=result["language_density"],
        freshness=result["freshness"],
        total_reviews=result["total_reviews"],
        review_count_score=result["review_count_score"],
        reviewer_count_score=result["reviewer_count_score"],
        language_density_score=result["language_density_score"],
        deltas=result["deltas"],
        summary=result["summary"],
        note=(
            "Counts and quality metrics are derived from the local Webz corpus. "
            "The authoritative review API is paid: the corpus here is the "
            "already-crawled, review-only dataset this project imported."
        ),
    )


@router.get("/markets")
async def list_markets() -> Dict[str, object]:
    """Supported Webz review markets (country codes + language hints)."""
    return {
        "markets": [
            {"country": "TH", "language": "th-TH", "name": "Pantip"},
            {"country": "BR", "language": "pt-BR", "name": "Boticário"},
            {"country": "JP", "language": "ja-JP", "name": "Eiga"},
            {"country": "US", "language": "en-US", "name": "Steam Community"},
            {"country": "IN", "language": "en-IN", "name": "Flipkart"},
        ]
    }
