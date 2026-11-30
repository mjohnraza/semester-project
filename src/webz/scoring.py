"""Webz scoring: a demand/proxy score from review volume, reviewer count,
domain influence, recency and language density.  It is a parallel to the App
Store ``relevance``/``volume``/``difficulty`` curves in
``src/appstore/scoring.py`` and ``src/appstore/demand.py``: a product with
41 recent reviews outranks one with 9 stale ones because review volume and
recency dominate the curve.

The score is deliberately transparent and deterministic so it can be unit
tested independently of the Webz API.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Dict, Optional, Sequence

# Review volume max (the corpus's 41-review pantip topic is the reference
# "huge" volume).  Volume saturates at 1.0 above this.
_MAX_REVIEWS = 100

# Recency half-life, in days: a review from 60 days ago contributes half of
# the same count from today.  Keeps a product with 41 recent reviews above
# one with 9 stale ones.
_RECENCY_HALF_LIFE_DAYS = 60.0

# Reviewer count caps influence of "bandwagon" signals.  ~20 reviewers is
# already a strong social proof signal.
_MAX_REVIEWERS = 200.0

# domain_rank inversion: smaller rank = more influential.
_MAX_DOMAIN_RANK = 100_000

# Language density: a market with >= 3 languages is fragmented; 1 language is
# the densest.  Clamp density to [0.25, 1.0].
_MIN_LANGUAGE_DENSITY = 0.25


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


def _sigmoid(x: float, midpoint: float, steepness: float = 1.0) -> float:
    return 1.0 / (1.0 + math.exp(-steepness * (x - midpoint)))


def _clamp(value: float, minimum: float = 0.0, maximum: float = 1.0) -> float:
    return max(minimum, min(maximum, value))


def _inverse_domain_rank(rank: Optional[int]) -> float:
    if rank is None or rank <= 0:
        return 0.0
    return _clamp(1.0 - (float(rank) / _MAX_DOMAIN_RANK))


def review_count_score(reviews_count: Optional[int]) -> float:
    """Volume contribution: 41 reviews should score well above 9."""
    if reviews_count is None or reviews_count < 0:
        return 0.0
    return _clamp(reviews_count / float(_MAX_REVIEWS))


def reviewer_count_score(reviewers_count: Optional[int]) -> float:
    """Social-proof contribution: a capped log curve."""
    if reviewers_count is None or reviewers_count < 0:
        return 0.0
    return _clamp(math.log1p(reviewers_count) / math.log1p(_MAX_REVIEWERS))


def recency_score(published: Optional[str], crawled: Optional[str]) -> float:
    """Recency contribution: half-life decay from the freshest timestamp."""
    days: Optional[float] = None
    for candidate in (published, crawled):
        candidate_days = _days_since(candidate)
        if candidate_days is not None and (days is None or candidate_days < days):
            days = candidate_days
    if days is None or days <= 0:
        return 1.0
    # Half-life decay: a review 60 days old contributes 0.5; 120 days old 0.25.
    return _clamp(math.pow(0.5, days / _RECENCY_HALF_LIFE_DAYS))


def language_density_score(languages: Sequence[str]) -> float:
    """Density contribution: a single language is the densest, many languages
    spread the same corpus thinner."""
    count = len({str(lang).strip().lower() for lang in languages if str(lang).strip()})
    if count == 0:
        return 0.5
    # 1 language = 1.0, 4+ = low density.  Shape it so a single-language
    # market (e.g. th) is highly dense and a multilingual one is not.
    return _clamp(1.0 - (count - 1) * 0.25, _MIN_LANGUAGE_DENSITY, 1.0)


def domain_influence_score(domain_rank: Optional[int]) -> float:
    """Influence contribution: smaller rank = more influential."""
    if domain_rank is None or domain_rank <= 0:
        return 0.0
    return _inverse_domain_rank(domain_rank)


def webz_score(
    *,
    reviews_count: Optional[int] = None,
    reviewers_count: Optional[int] = None,
    domain_rank: Optional[int] = None,
    published: Optional[str] = None,
    crawled: Optional[str] = None,
    languages: Optional[Sequence[str]] = None,
) -> Dict[str, object]:
    """Compute the Webz demand proxy score from review metadata.

    Returns the composite score (0-100) plus the transparent component
    contributions so the radar can expose them per market.
    """
    count = review_count_score(reviews_count)
    reviewers = reviewer_count_score(reviewers_count)
    recency = recency_score(published, crawled)
    influence = domain_influence_score(domain_rank)
    density = language_density_score(languages or [])

    # Volume + recency dominate: 41 recent reviews must clearly outrank 9 stale
    # ones.  Recency is given a strong weight and the volume term saturates
    # above _MAX_REVIEWS.
    score = round(
        100.0
        * (
            0.45 * count
            + 0.25 * recency
            + 0.15 * reviewers
            + 0.10 * influence
            + 0.05 * density
        ),
        1,
    )
    return {
        "score": score,
        "components": {
            "review_count": round(count * 100.0, 1),
            "recency": round(recency * 100.0, 1),
            "reviewers": round(reviewers * 100.0, 1),
            "domain_rank": round(influence * 100.0, 1),
            "language_density": round(density * 100.0, 1),
        },
        "basis": (
            f"f({_MAX_REVIEWS} max reviews, "
            f"{_RECENCY_HALF_LIFE_DAYS}-day recency half-life, "
            f"{_MAX_REVIEWERS} reviewer cap, "
            f"{_MAX_DOMAIN_RANK} domain-rank cap)"
        ),
        "reviewed_at": _now_iso(),
    }


__all__ = [
    "_clamp",
    "_days_since",
    "_inverse_domain_rank",
    "_MAX_REVIEWS",
    "_MAX_REVIEWERS",
    "_RECENCY_HALF_LIFE_DAYS",
    "_MAX_DOMAIN_RANK",
    "_MIN_LANGUAGE_DENSITY",
    "language_density_score",
    "reviewer_count_score",
    "recency_score",
    "review_count_score",
    "domain_influence_score",
    "webz_score",
]
