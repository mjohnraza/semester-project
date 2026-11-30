"""Tests for hybrid RAG retrieval, BM25, and vector store."""
import pytest
from src.data.loader import catalog
from src.retrieval.bm25_search import BM25SearchEngine
from src.retrieval.vector_store import SemanticVectorStore
from src.retrieval.hybrid_retriever import HybridRetriever
from src.models.query import UserQuery


@pytest.fixture
def products():
    return catalog.get_all()


def test_bm25_search(products):
    bm25 = BM25SearchEngine(products)
    results = bm25.search("vector database open source", top_k=3)
    assert len(results) > 0
    top_prod, score = results[0]
    assert score > 0.0
    assert "vector" in top_prod.description.lower() or "vector" in top_prod.name.lower() or "vector" in top_prod.tags


def test_vector_store_search(products):
    vstore = SemanticVectorStore(products)
    results = vstore.search("web scraping dynamic browser pages", top_k=3)
    assert len(results) > 0
    top_prod, sim = results[0]
    assert sim > 0.0
    assert any(term in (top_prod.name + top_prod.description).lower() for term in ["crawl", "scrape", "playwright", "firecrawl"])


@pytest.mark.asyncio
async def test_hybrid_retriever(products):
    retriever = HybridRetriever(products)
    query = UserQuery(raw_query="observability APM error tracking", top_k=5)
    candidates = await retriever.retrieve(query)
    assert len(candidates) > 0
    ids = [p.id for p, _ in candidates]
    assert any(expected in ids for expected in ["sentry-monitoring", "opentelemetry-standard"])


@pytest.mark.asyncio
async def test_retrieval_agent_rehydrates_serialized_live_products(products):
    """LangGraph turns live evidence into dicts; retrieval must still use it."""
    from src.agents.retrieval_agent import RetrievalAgent
    from src.agents.state import AgentState
    from src.models.product import DigitalProduct

    live = DigitalProduct.model_validate(products[0].model_dump(mode="json"))
    live.id = "web-manifestation-journal"
    live.name = "Manifestation Journal"
    live.description = "A guided manifestation journal for daily practice."
    live.tags = ["manifestation", "journal"]
    live.source_url = "https://example.com/manifestation-journal"

    state = AgentState(
        trace_id="test-live-product",
        query=UserQuery(raw_query="manifestation journal", top_k=5),
        crawled_evidence=[{"product": live.model_dump(mode="json")}],
    )
    result = await RetrievalAgent(HybridRetriever(products)).process(state)

    ids = [product.id for product, _ in result.retrieved_candidates]
    assert "web-manifestation-journal" in ids
    assert any("1 from live web" in note for note in result.audit_notes)
