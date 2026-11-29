"""Tests for the SSRF guard, crawler extraction honesty, and prompt constraints."""
import pytest

from src.agents.requirement_analyzer import RequirementAnalysisAgent
from src.agents.state import AgentState
from src.data.crawler import CrawlError, crawler
from src.models.query import UserQuery
from src.security.url_guard import BlockedURLError, validate_outbound_url


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Windows/win.ini",
        "http://127.0.0.1:8080/internal",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/",
        "http://user:pass@example.com/",
        "javascript:alert(1)",
        "not-a-url",
    ],
)
def test_ssrf_guard_blocks_unsafe_urls(url):
    with pytest.raises(BlockedURLError):
        validate_outbound_url(url, resolve_dns=False)


def test_ssrf_guard_allows_public_ip():
    assert validate_outbound_url("https://93.184.216.34/", resolve_dns=False).startswith("https://")


@pytest.mark.asyncio
async def test_crawler_blocks_private_urls_before_fetching():
    with pytest.raises(CrawlError):
        await crawler.scrape_url("http://127.0.0.1:9/internal")


@pytest.mark.asyncio
async def test_crawler_extracts_real_fields_and_refuses_empty_pages():
    product = await crawler.extract_product_schema(
        {
            "url": "https://acme.example/pricing",
            "markdown": (
                "# Acme Vector Engine\n\n"
                "Acme is a vector database for semantic search with metadata filtering support.\n\n"
                "Pricing starts at $25/month with a free tier for developers.\n\n"
                "Licensed under the Apache 2.0 license.\n\n"
                "- Metadata Filtering\n"
                "- Hybrid Search\n"
            ),
            "metadata": {},
            "source": "http_fetch",
        }
    )
    assert product.name == "Acme Vector Engine"
    assert product.pricing.starting_price_usd_monthly == 25.0
    assert product.license == "Apache-2.0"
    assert "Metadata Filtering" in product.features
    # No invented generic features or fixed price.
    assert "Cloud Integration" not in product.features

    with pytest.raises(CrawlError):
        await crawler.extract_product_schema({"url": "https://acme.example/empty", "markdown": ""})


@pytest.mark.asyncio
async def test_requirement_parser_extracts_mandatory_features_budget_and_licence():
    agent = RequirementAnalysisAgent()

    query = UserQuery(
        raw_query=(
            "I need a vector database under 50 dollars with metadata filtering "
            "and Python support"
        )
    )
    state = await agent.process(AgentState(trace_id="t1", query=query))
    assert state.query.max_monthly_budget == 50.0
    assert "Metadata Filtering" in state.query.required_features

    # Word-boundary licence matching: "submit" must not imply open source.
    false_positive = await agent.process(
        AgentState(trace_id="t2", query=UserQuery(raw_query="submit a report about CRM tools"))
    )
    assert false_positive.query.must_have_open_source is False

    # Developer tools take precedence over the generic API branch for FastAPI.
    category = await agent.process(
        AgentState(trace_id="t3", query=UserQuery(raw_query="best FastAPI framework for Python"))
    )
    assert category.query.category.value == "Developer Tools"


@pytest.mark.asyncio
async def test_retrieval_rejects_unrelated_queries():
    from src.retrieval.hybrid_retriever import HybridRetriever

    retriever = HybridRetriever()
    results = await retriever.retrieve(UserQuery(raw_query="banana smoothie recipe for breakfast"))
    assert results == []
