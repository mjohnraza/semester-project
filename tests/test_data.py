"""Tests for data preprocessing and catalog management."""
import pytest
from src.data.preprocessor import DataPreprocessor
from src.data.loader import ProductCatalog
from src.models.product import DigitalProduct, ProductCategory, PricingDetail, PricingModel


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
