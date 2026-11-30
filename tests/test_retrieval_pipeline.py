"""Tests for the staged retrieval pipeline (query prep through diversity)."""
import pytest

from src.data.loader import catalog
from src.models.product import DigitalProduct, ProductCategory
from src.models.query import UserQuery
from src.retrieval.hybrid_retriever import HybridRetriever
from src.retrieval.pipeline import RetrievalPipeline

EXPECTED_STAGES = [
    "candidate_generation",
    "fusion",
    "deduplication",
    "relevance_gate",
    "rerank",
    "diversity",
]


def _product(product_id, name, description, features=None):
    return DigitalProduct(
        id=product_id,
        name=name,
        tagline=description[:100],
        category=ProductCategory.AI_TOOLS,
        description=description,
        features=features or [],
        source_url=f"https://example.com/{product_id}",
        provenance_source="test",
    )


def test_prepare_query_expands_catalog_vocabulary():
    pipeline = RetrievalPipeline(catalog.get_all())
    prepared = pipeline.prepare_query(UserQuery(raw_query="web scraping tool"))

    assert prepared.original == "web scraping tool"
    assert "crawler" in prepared.expanded
    assert "scraping" in prepared.synonyms_applied
    assert "crawler" in prepared.terms


@pytest.mark.asyncio
async def test_pipeline_records_every_stage():
    pipeline = RetrievalPipeline(catalog.get_all())
    candidates, diagnostics = await pipeline.run(
        UserQuery(raw_query="observability APM error tracking", top_k=5)
    )

    assert candidates
    assert diagnostics.stage_names() == EXPECTED_STAGES
    assert diagnostics.from_cache is False
    assert diagnostics.backends["sparse"] == "bm25"
    assert diagnostics.backends["dense"] in {"tfidf", "sentence-transformers"}
    assert diagnostics.candidate_count == len(candidates)
    assert diagnostics.as_dict()["stages"][0]["stage"] == "candidate_generation"


@pytest.mark.asyncio
async def test_pipeline_rejects_unrelated_query_at_the_gate():
    pipeline = RetrievalPipeline(catalog.get_all())
    candidates, diagnostics = await pipeline.run(
        UserQuery(raw_query="banana smoothie recipe for breakfast")
    )

    assert candidates == []
    assert diagnostics.stage_names()[-1] == "relevance_gate"
    assert diagnostics.stages[-1].candidates_out == 0


@pytest.mark.asyncio
async def test_pipeline_returns_nothing_for_an_empty_query():
    pipeline = RetrievalPipeline(catalog.get_all())
    candidates, diagnostics = await pipeline.run(UserQuery(raw_query="   "))

    assert candidates == []
    assert diagnostics.stage_names() == ["query_preparation"]


@pytest.mark.asyncio
async def test_pipeline_deduplicates_products_with_the_same_name():
    base = catalog.get_by_id("qdrant-vector-db")
    duplicate = base.model_copy(update={"id": "qdrant-vector-db-copy"})
    pipeline = RetrievalPipeline([base, duplicate, *catalog.get_all()[:5]])

    candidates, diagnostics = await pipeline.run(
        UserQuery(raw_query="qdrant vector database with metadata filtering", top_k=5)
    )

    ids = [product.id for product, _ in candidates]
    assert "qdrant-vector-db" in ids or "qdrant-vector-db-copy" in ids
    assert not {"qdrant-vector-db", "qdrant-vector-db-copy"} <= set(ids)
    dedupe_stage = next(s for s in diagnostics.stages if s.stage == "deduplication")
    assert dedupe_stage.note == "removed=1"


@pytest.mark.asyncio
async def test_pipeline_boosts_an_exact_product_name_mention():
    pipeline = RetrievalPipeline(catalog.get_all())
    candidates, _ = await pipeline.run(
        UserQuery(raw_query="how does sentry monitoring compare to alternatives", top_k=3)
    )

    assert candidates
    assert candidates[0][0].id == "sentry-monitoring"


@pytest.mark.asyncio
async def test_pipeline_diversity_keeps_a_distinct_candidate():
    alpha = _product(
        "vector-alpha",
        "Vector Alpha",
        "Vector search engine with embeddings for semantic retrieval and similarity search.",
    )
    beta = _product(
        "vector-beta",
        "Vector Beta",
        "Vector search engine with embeddings for semantic retrieval and similarity search.",
    )
    gamma = _product(
        "vector-gamma",
        "Vector Gamma",
        "Vector database tuned for image similarity and visual search workloads.",
    )
    pipeline = RetrievalPipeline([alpha, beta, gamma])

    candidates, diagnostics = await pipeline.run(
        UserQuery(raw_query="vector search", top_k=2)
    )

    ids = [product.id for product, _ in candidates]
    assert len(ids) == 2
    assert "vector-gamma" in ids
    assert diagnostics.stage_names()[-1] == "diversity"


@pytest.mark.asyncio
async def test_retrieve_with_diagnostics_reports_cache_hits():
    retriever = HybridRetriever()
    query = UserQuery(raw_query="vector database with metadata filtering", top_k=5)

    first_candidates, first_diagnostics = await retriever.retrieve_with_diagnostics(query)
    second_candidates, second_diagnostics = await retriever.retrieve_with_diagnostics(query)

    assert first_candidates
    assert first_diagnostics.from_cache is False
    assert second_diagnostics.from_cache is True
    assert second_diagnostics.stage_names() == ["cache"]
    assert [p.id for p, _ in first_candidates] == [p.id for p, _ in second_candidates]
