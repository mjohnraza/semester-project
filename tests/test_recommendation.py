"""Tests for recommendation engine, constraint scoring, and grounded explainer."""
import pytest
from src.data.loader import catalog
from src.recommendation.engine import RecommendationEngine
from src.models.query import UserQuery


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
