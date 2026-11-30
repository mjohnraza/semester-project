"""Tests for the Shopify and Amazon marketplace ingestion parsers."""
import pytest
from src.data.crawler import (
    SOURCE_INGESTION_PARSERS,
    AmazonIngestionParser,
    ShopifyIngestionParser,
    WebDataCrawler,
    crawler,
)
from src.models.product import PricingModel, ProductCategory

SHOPIFY_URL = "https://acme-supply.myshopify.com/products/notion-second-brain-template"
AMAZON_URL = "https://www.amazon.com/dp/B08N5WRWNW"


def _shopify_page():
    return {
        "url": SHOPIFY_URL,
        "source": "firecrawl_live",
        "markdown": (
            "# Second Brain Notion Template\n\n"
            "A ready-to-use Notion workspace that organises notes, projects and goals in one place.\n\n"
            "## What's included\n\n"
            "- 12 linked databases for notes, tasks and goals\n"
            "- Weekly review dashboard\n\n"
            "Sale price $24.00\n"
        ),
        "metadata": {
            "title": "Second Brain Notion Template – Acme Supply",
            "description": "A ready-to-use Notion workspace that organises notes, projects and goals in one place.",
            "vendor": "Acme Supply",
            "product:price:amount": "24.00",
            "product:price:currency": "USD",
            "product:tag": ["notion", "template", "productivity"],
        },
    }


def _amazon_page():
    return {
        "url": AMAZON_URL,
        "source": "firecrawl_live",
        "markdown": (
            "$29.99\n\n"
            "4.6 out of 5 stars 1,234 ratings\n\n"
            "## About this item\n\n"
            "- Covers Python fundamentals through hands-on projects\n"
            "- Includes exercises at the end of every chapter\n\n"
            "## Product details\n\n"
            "- Publisher: No Starch Press\n"
        ),
        "metadata": {
            "title": (
                "Amazon.com: Python Crash Course, 3rd Edition: A Hands-On, "
                "Project-Based Introduction to Programming : Eric Matthes: Kindle Store"
            ),
            "description": "A hands-on, project-based introduction to programming with Python.",
        },
    }


def test_parsers_are_wired_into_the_crawler():
    assert isinstance(SOURCE_INGESTION_PARSERS[0], ShopifyIngestionParser)
    assert isinstance(SOURCE_INGESTION_PARSERS[1], AmazonIngestionParser)
    assert isinstance(crawler.parser_for(SHOPIFY_URL), ShopifyIngestionParser)
    assert isinstance(crawler.parser_for(AMAZON_URL), AmazonIngestionParser)
    assert crawler.parser_for("https://acme.example/pricing") is None


def test_shopify_parser_reads_meta_price_vendor_and_tags():
    parser = ShopifyIngestionParser()
    page = _shopify_page()
    fields = parser.parse(page["url"], page["markdown"], page["metadata"])

    assert fields.source == "shopify"
    assert fields.name == "Second Brain Notion Template"
    assert fields.price == 24.0
    assert fields.category == ProductCategory.DIGITAL_RESOURCES
    assert fields.tags == ["notion", "template", "productivity"]
    assert fields.metadata["vendor"] == "Acme Supply"
    assert fields.metadata["currency"] == "USD"
    assert "12 linked databases for notes, tasks and goals" in fields.features


@pytest.mark.asyncio
async def test_shopify_extraction_end_to_end():
    page = _shopify_page()
    product = await crawler.extract_product_schema(page)

    assert product.name == "Second Brain Notion Template"
    assert product.pricing.model == PricingModel.PAID
    assert product.pricing.starting_price_usd_monthly == 24.0
    assert product.category == ProductCategory.DIGITAL_RESOURCES
    assert "notion" in product.tags
    assert product.metadata["ingestor"] == "shopify"
    assert product.metadata["vendor"] == "Acme Supply"
    assert product.source_url == SHOPIFY_URL


@pytest.mark.asyncio
async def test_shopify_free_product_has_no_invented_price():
    page = _shopify_page()
    page["metadata"]["product:price:amount"] = "0"
    page["markdown"] = page["markdown"].replace("Sale price $24.00", "Free download")

    product = await crawler.extract_product_schema(page)

    assert product.pricing.starting_price_usd_monthly == 0.0
    assert product.pricing.free_tier_available is True


def test_amazon_parser_reads_asin_title_price_rating_and_bullets():
    parser = AmazonIngestionParser()
    page = _amazon_page()
    fields = parser.parse(page["url"], page["markdown"], page["metadata"])

    assert fields.source == "amazon"
    assert fields.name.startswith("Python Crash Course, 3rd Edition")
    assert "Kindle Store" not in fields.name
    assert fields.price == 29.99
    assert fields.category == ProductCategory.DIGITAL_RESOURCES
    assert fields.metadata["asin"] == "B08N5WRWNW"
    assert fields.rating is not None
    assert fields.rating.average_rating == 4.6
    assert fields.rating.review_count == 1234
    assert "Covers Python fundamentals through hands-on projects" in fields.features


@pytest.mark.asyncio
async def test_amazon_extraction_end_to_end():
    page = _amazon_page()
    product = await crawler.extract_product_schema(page)

    assert "Kindle Store" not in product.name
    assert product.pricing.model == PricingModel.PAID
    assert product.pricing.starting_price_usd_monthly == 29.99
    assert product.rating_summary is not None
    assert product.rating_summary.review_count == 1234
    assert product.metadata["ingestor"] == "amazon"
    assert product.metadata["asin"] == "B08N5WRWNW"


def test_amazon_search_pages_are_not_treated_as_products():
    parser = AmazonIngestionParser()
    assert parser.matches("https://www.amazon.com/s?k=python+book") is False
    assert crawler.parser_for("https://www.amazon.com/s?k=python+book") is None


@pytest.mark.asyncio
async def test_non_marketplace_pages_keep_generic_heuristics():
    product = await crawler.extract_product_schema(
        {
            "url": "https://acme.example/pricing",
            "source": "http_fetch",
            "markdown": (
                "# Acme Vector Engine\n\n"
                "Acme is a vector database for semantic search with metadata filtering support.\n\n"
                "Pricing starts at $25/month with a free tier for developers.\n\n"
                "- Metadata Filtering\n"
            ),
            "metadata": {},
        }
    )

    assert product.category == ProductCategory.VECTOR_DATABASES
    assert product.pricing.starting_price_usd_monthly == 25.0
    assert product.metadata["extraction"] == "page_markdown_heuristics"
    assert "ingestor" not in product.metadata


def test_custom_parser_registry_overrides_defaults():
    class _Recorder(ShopifyIngestionParser):
        source = "recorder"

    custom = WebDataCrawler(parsers=(_Recorder(),))
    assert custom.parser_for(SHOPIFY_URL).source == "recorder"
    assert custom.parser_for(AMAZON_URL) is None
