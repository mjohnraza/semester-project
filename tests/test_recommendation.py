"""Tests for recommendation engine, constraint scoring, and grounded explainer."""
from datetime import datetime, timedelta, timezone

import pytest
from src.data.loader import catalog
from src.models.product import DigitalProduct, PricingDetail, ProductCategory
from src.models.query import UserQuery
from src.recommendation.engine import RecommendationEngine
from src.recommendation.explainer import RecommendationExplainer


def _collected_product(collected_at):
    return DigitalProduct(
        id="audit-probe",
        name="Audit Probe",
        tagline="Provenance probe for explainer tests",
        category=ProductCategory.VECTOR_DATABASES,
        description="Vector database with metadata filtering for audit tests.",
        features=["Metadata filtering"],
        pricing=PricingDetail(starting_price_usd_monthly=0.0),
        source_url="https://example.com/audit-probe",
        collected_at=collected_at,
    )


def test_recommendation_engine_constraint_filtering():
    engine = RecommendationEngine()
    prods = catalog.get_all()
    scored = [(p, 0.85) for p in prods]

    # Query with strict zero budget and open source requirement
    query = UserQuery(
        raw_query="vector database",
        max_monthly_budget=0.0,
        must_have_open_source=True,
        top_k=5,
    )

    items = engine.process_recommendations(scored, query)
    assert len(items) > 0
    
    top_item = items[0]
    # Top item should have high score and free or open-source tier
    assert top_item.score > 0
    assert top_item.budget_fit_score >= 0.65
    assert len(top_item.pros) > 0
    assert len(top_item.evidence_links) > 0
    assert top_item.evidence_links[0].startswith("http")


def test_novelty_note_flags_stale_products_with_their_real_age():
    product = _collected_product(datetime.now(timezone.utc) - timedelta(days=400))

    result = RecommendationExplainer().generate_explanation(
        product, UserQuery(raw_query="vector database"), 90.0
    )

    assert "Indexed 400 days ago" in result["novelty_note"]
    assert "verify current pricing/features" in result["novelty_note"]
    assert "Recently indexed" not in result["novelty_note"]


def test_novelty_note_stays_quiet_between_fresh_and_stale():
    product = _collected_product(datetime.now(timezone.utc) - timedelta(days=200))

    result = RecommendationExplainer().generate_explanation(
        product, UserQuery(raw_query="vector database"), 90.0
    )

    assert result["novelty_note"] == ""


def test_novelty_note_reports_fresh_products_and_handles_naive_timestamps():
    explainer = RecommendationExplainer()
    fresh = _collected_product(datetime.now(timezone.utc) - timedelta(days=10))
    naive = _collected_product(
        datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=500)
    )

    fresh_result = explainer.generate_explanation(fresh, UserQuery(raw_query="vector database"), 80.0)
    naive_result = explainer.generate_explanation(naive, UserQuery(raw_query="vector database"), 80.0)

    assert "Recently indexed (10 days ago)" in fresh_result["novelty_note"]
    assert "Indexed 500 days ago" in naive_result["novelty_note"]
