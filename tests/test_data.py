"""Tests for data preprocessing and catalog management."""
import json
import pytest
from src.data.preprocessor import DataPreprocessor
from src.data.loader import ProductCatalog
from src.models.product import DigitalProduct, ProductCategory, PricingDetail, PricingModel
from src.models.preference import (
    CollectPairRequest,
    CompareRequest,
    CompareResponse,
    ConfirmRequest,
    FeedbackRequest,
    FeedbackResponse,
    ListPairsResponse,
    PreferenceRead,
    PreferenceStatusResponse,
)
from src.models.preference import (
    CollectPairRequest,
    CompareRequest,
    CompareResponse,
    ConfirmRequest,
    FeedbackRequest,
    FeedbackResponse,
    ListPairsResponse,
    PreferenceRead,
    PreferenceStatusResponse,
)


def test_clean_text():
    dirty = "  Qdrant   Vector   DB\n\t  "
    assert DataPreprocessor.clean_text(dirty) == "Qdrant Vector DB"


def test_normalize_product():
    raw = {
        "id": "test-prod",
        "name": "  Test Product  ",
        "tagline": "  Tagline here ",
        "category": "AI Tools",
        "description": "  A cool tool ",
        "features": [" Feat 1 ", "", " Feat 2 "],
        "tags": ["AI", "ai", "Tool"],
        "source_url": "https://example.com",
    }
    norm = DataPreprocessor.normalize_product(raw)
    assert norm["name"] == "Test Product"
    assert len(norm["features"]) == 2
    assert "ai" in norm["tags"]
    assert "pricing" in norm


def test_deduplicate_products():
    p1 = DigitalProduct(
        id="prod-1",
        name="Tool A",
        tagline="A tool",
        category=ProductCategory.DEVELOPER_TOOLS,
        description="desc",
        source_url="https://example.com/1",
    )
    p2 = DigitalProduct(
        id="prod-1",
        name="Tool A Duplicate",
        tagline="A tool dup",
        category=ProductCategory.DEVELOPER_TOOLS,
        description="desc",
        source_url="https://example.com/1",
    )
    p3 = DigitalProduct(
        id="prod-2",
        name="Tool B",
        tagline="B tool",
        category=ProductCategory.DEVELOPER_TOOLS,
        description="desc",
        source_url="https://example.com/2",
    )
    unique, count = DataPreprocessor.deduplicate_products([p1, p2, p3])
    assert len(unique) == 2
    assert count == 1


def test_catalog_query(tmp_path):
    catalog = ProductCatalog()
    products = catalog.get_all()
    assert len(products) > 0
    qdrant = catalog.get_by_id("qdrant-vector-db")
    assert qdrant is not None
    assert qdrant.category == ProductCategory.VECTOR_DATABASES


def test_preference_data_store(tmp_path):
    """Preference pairs are stored per user and are never shared."""
    from src.appstore.store import DataStore

    store_a = DataStore(str(tmp_path / "a.sqlite3"))
    store_b = DataStore(str(tmp_path / "b.sqlite3"))

    record = store_a.collect_pair(
        slug="demo",
        user_id="usr_a",
        query_text="open source vector db",
        product_a_id="qdrant-vector-db",
        product_b_id="pinecone-vector-db",
        chosen="a",
        reason="better fits budget",
    )
    assert record["status"] == "collected"
    assert record["chosen"] == "a"

    # The other user cannot see our pair.
    others = store_b.list_pairs(slug="demo", user_id="usr_b")
    assert others == []

    # The pair belongs to the collector only.
    assert store_a.get_pair(record["id"], user_id="usr_a") is not None
    assert store_a.get_pair(record["id"], user_id="usr_b") is None

    # Feedback attaches to the pair.
    updated = store_a.store_feedback(
        slug="demo",
        user_id="usr_a",
        pair_id=record["id"],
        score=1.0,
        comment="exactly what I wanted",
    )
    assert updated["status"] == "collected"
    data = json.loads(updated["data"])
    assert data["feedback"][0]["score"] == 1.0
    assert data["feedback"][0]["comment"] == "exactly what I wanted"

    # Confirmation marks the pair applied.
    confirmed = store_a.confirm_pair(
        slug="demo",
        user_id="usr_a",
        pair_id=record["id"],
        chosen_product_id="qdrant-vector-db",
        reason="confirmed the choice",
        products=["qdrant-vector-db", "pinecone-vector-db"],
        applied=True,
    )
    assert confirmed is True
    refreshed = store_a.get_pair(record["id"], user_id="usr_a")
    assert refreshed["status"] == "confirmed"

    store_a.close()
    store_b.close()
