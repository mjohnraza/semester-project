"""Webz product / demand-proxy models and the recommendation composite.

Two things live here:

* ``WebzScore``/``WebzMarket`` are the domain objects the recommendation engine
  carries (volume, reviewer count, inverted domain rank, recency, language
  density).  They mirror how ``src/appstore/scoring.py`` exposes
  ``volume``/``difficulty``/``market_opportunity`` so the Webz radar reuses the
  same composite machinery with different measurement dimensions.
* ``webz_demand_proxy`` is the demand proxy that the composite scoring layer
  consumes, parallel to App Store's ``creation_decision`` curve.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from src.webz.scoring import webz_score


@dataclass(frozen=True)
class WebzScore:
    """Demand proxy from review volume, reviewer count, influence, recency and
    language density.  Smaller ``domain_rank`` means a more influential source,
    so that term is inverted at the corpus level and re-used here."""

    reviews_count: Optional[int] = None
    reviewers_count: Optional[int] = None
    domain_rank: Optional[int] = None
    published: Optional[str] = None
    crawled: Optional[str] = None
    languages: Sequence[str] = field(default_factory=list)

    def compute(self) -> "WebzScoreResult":
        return WebzScoreResult(**webz_score(
            reviews_count=self.reviews_count,
            reviewers_count=self.reviewers_count,
            domain_rank=self.domain_rank,
            published=self.published,
            crawled=self.crawled,
            languages=list(self.languages),
        ))

    def to_dict(self) -> Dict[str, object]:
        return {
            "reviews_count": self.reviews_count,
            "reviewers_count": self.reviewers_count,
            "domain_rank": self.domain_rank,
            "published": self.published,
            "crawled": self.crawled,
            "languages": list(self.languages),
            **self.compute().model_dump(),
        }


@dataclass(frozen=True)
class WebzScoreResult:
    """The composite demand proxy, plus the component breakdown the UI and the
    bundle endpoint expose."""

    score: float
    components: Dict[str, float]
    basis: str
    reviewed_at: str

    def model_dump(self) -> Dict[str, object]:
        return {
            "score": self.score,
            "components": self.components,
            "basis": self.basis,
            "reviewed_at": self.reviewed_at,
        }


@dataclass(frozen=True)
class WebzMarket:
    """One market's Webz measurement: a source domain, its review volume and
    the same composite score the recommendation engine consumes."""

    market: str
    source_domain: Optional[str] = None
    site_section: Optional[str] = None
    section_title: Optional[str] = None
    reviews_count: Optional[int] = None
    reviewers_count: Optional[int] = None
    domain_rank: Optional[int] = None
    country: Optional[str] = None
    published: Optional[str] = None
    crawled: Optional[str] = None
    languages: Sequence[str] = field(default_factory=list)
    score: float = 0.0
    components: Dict[str, float] = field(default_factory=dict)
    reviewed_at: str = ""

    def compute(self) -> WebzScoreResult:
        return WebzScoreResult(**webz_score(
            reviews_count=self.reviews_count,
            reviewers_count=self.reviewers_count,
            domain_rank=self.domain_rank,
            published=self.published,
            crawled=self.crawled,
            languages=list(self.languages),
        ))

    def model_dump(self) -> Dict[str, object]:
        return {
            "market": self.market,
            "source_domain": self.source_domain,
            "site_section": self.site_section,
            "section_title": self.section_title,
            "reviews_count": self.reviews_count,
            "reviewers_count": self.reviewers_count,
            "domain_rank": self.domain_rank,
            "country": self.country,
            "published": self.published,
            "crawled": self.crawled,
            "languages": list(self.languages),
            **self.compute().model_dump(),
        }


# ---------------------------------------------------------------------------
# Demand proxy: parallel to App Store's relevance/volume/difficulty curve.
# ---------------------------------------------------------------------------


def webz_demand_proxy(markets: Sequence[WebzMarket]) -> Dict[str, object]:
    """Aggregate a set of Webz markets into a demand-vs-competitiveness decision.

    Mirrors ``src/appstore/demand.py:creation_decision`` so the story the user
    reads is the same shape: ``promising`` when demand is solid and reviewers are
    concentrated, ``crowded`` when the top reviews are already dominated, and
    ``low_demand`` when the corpus is thin.
    """
    checked = [m for m in markets if m.reviews_count is not None and m.reviews_count > 0]
    if not checked:
        return {
            "decision": "insufficient_evidence",
            "demand_score": None,
            "difficulty_score": None,
            "reason": "No Webz market returned a checked review measurement.",
            "measured_markets": 0,
        }

    mean_count = sum(float(m.reviews_count) for m in checked) / len(checked)
    reviewer_scores = [float(m.reviewers_count or 0) for m in checked]
    density_scores = [float(m.components.get("language_density", 100.0)) for m in checked]
    influence_scores = [float(m.components.get("domain_rank", 0.0)) for m in checked]

    mean_reviewers = sum(reviewer_scores) / len(reviewer_scores) if reviewer_scores else 0.0
    mean_density = sum(density_scores) / len(density_scores) if density_scores else 0.0
    mean_influence = sum(influence_scores) / len(influence_scores) if influence_scores else 0.0

    # Lower mean influence = less crowded, so a *lower* number is *better* for
    # the competitive axis.  Density here is the language density (0-100, higher
    # = denser), so we invert it for the decision curve.
    competitive_density = 100.0 - mean_density

    if mean_count < 25:
        decision = "low_demand"
        reason = "Thinnest review corpus across the measured markets."
    elif mean_influence > 70 or mean_density < 35:
        # Very influential sources dominate the conversation, or a single
        # language segment is unusually concentrated: treat as crowded.
        decision = "crowded"
        reason = "Review volume is present but one influential source or language segment dominates."
    elif mean_count >= 40 and (mean_density is None or mean_density <= 60):
        decision = "promising"
        reason = "Solid recent review volume with no single dominant voice."
    else:
        decision = "uncertain"
        reason = "Demand and competition are mixed; more markets would help."

    demand_score = round(max(0.0, min(100.0, mean_count - 0.25 * (100.0 - competitive_density))), 1)

    return {
        "decision": decision,
        "demand_score": demand_score,
        "difficulty_score": round(max(0.0, min(100.0, mean_influence * 0.4 + (100.0 - mean_density) * 0.2)), 1),
        "volume_score": round(max(0.0, min(100.0, mean_count)), 1),
        "mean_reviewers": round(mean_reviewers, 1),
        "mean_density": round(mean_density, 1),
        "mean_influence": round(mean_influence, 1),
        "reason": reason,
        "measured_markets": len(checked),
        "basis": "Review volume, reviewer concentration, language density and inverted domain influence.",
    }
