"""Hybrid retrieval facade: BM25 + dense search through a staged pipeline.

The scoring stages live in :mod:`src.retrieval.pipeline`; this module keeps the
public :class:`HybridRetriever` contract (cached results, catalog reload) that
agents, the MCP server and the benchmark harness already depend on.
"""
import logging
from typing import List, Optional, Tuple

from src.config import settings
from src.data.loader import catalog
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.optimization.cache import make_cache_key, retrieval_cache
from src.retrieval.bm25_search import BM25SearchEngine
from src.retrieval.pipeline import (
    RetrievalDiagnostics,
    RetrievalPipeline,
    RetrievalStageTrace,
)
from src.retrieval.reranker import ProductReranker
from src.retrieval.vector_store import SemanticVectorStore
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class HybridRetriever:
    """Orchestrates the BM25 + vector pipeline with cached, auditable results."""

    def __init__(
        self,
        products: Optional[List[DigitalProduct]] = None,
        rrf_k: int = 60,
        pipeline: Optional[RetrievalPipeline] = None,
    ):
        self.products = list(products) if products is not None else catalog.get_all()
        self.rrf_k = rrf_k
        self.bm25_engine = BM25SearchEngine(self.products)
        self.vector_store = SemanticVectorStore(self.products)
        self.reranker = ProductReranker()
        self.pipeline = pipeline or RetrievalPipeline(
            self.products,
            bm25_engine=self.bm25_engine,
            vector_store=self.vector_store,
            reranker=self.reranker,
            rrf_k=self.rrf_k,
        )

    def reload(self, products: Optional[List[DigitalProduct]] = None) -> None:
        """Re-index when new products are crawled or added."""
        self.products = list(products) if products is not None else catalog.get_all()
        self.bm25_engine = BM25SearchEngine(self.products)
        self.vector_store = SemanticVectorStore(self.products)
        self.pipeline = RetrievalPipeline(
            self.products,
            bm25_engine=self.bm25_engine,
            vector_store=self.vector_store,
            reranker=self.reranker,
            rrf_k=self.rrf_k,
        )
        # A catalog change invalidates every retrieval result derived from it.
        retrieval_cache.clear()

    def _cache_key(self, query: UserQuery, candidate_pool_size: int) -> str:
        return make_cache_key(
            "retrieval",
            query.model_dump(mode="json"),
            candidate_pool_size,
            query.top_k,
            self.rrf_k,
            tuple(product.id for product in self.products),
        )

    @trace_agent_execution(agent_name="HybridRetriever", event_type="hybrid_retrieval")
    async def retrieve(
        self,
        query: UserQuery,
        candidate_pool_size: int = 15,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Return the reranked, diverse candidate list for ``query``."""
        candidates, _diagnostics = await self.retrieve_with_diagnostics(
            query, candidate_pool_size=candidate_pool_size
        )
        return candidates

    async def retrieve_with_diagnostics(
        self,
        query: UserQuery,
        candidate_pool_size: int = 15,
    ) -> Tuple[List[Tuple[DigitalProduct, float]], RetrievalDiagnostics]:
        """Like :meth:`retrieve`, but also returns the per-stage audit trail."""
        cache_key = self._cache_key(query, candidate_pool_size)
        cached = retrieval_cache.get(cache_key)
        if cached is not None:
            by_id = {product.id: product for product in self.products}
            candidates = [(by_id[pid], score) for pid, score in cached if pid in by_id]
            diagnostics = RetrievalDiagnostics(
                query=query.raw_query,
                expanded_query=query.raw_query,
                backends={
                    "sparse": "bm25",
                    "dense": self.vector_store.backend_name,
                },
                stages=[
                    RetrievalStageTrace("cache", 0, len(candidates), 0.0, "retrieval_cache_hit")
                ],
                from_cache=True,
            )
            return candidates, diagnostics

        candidates, diagnostics = await self.pipeline.run(
            query, candidate_pool_size=candidate_pool_size
        )
        if candidates:
            retrieval_cache.set(
                cache_key, [(product.id, score) for product, score in candidates]
            )
        logger.info(
            "Hybrid retrieval finished: %s candidates for '%s' via %s (%s)",
            len(candidates),
            query.raw_query,
            "/".join(diagnostics.stage_names()),
            diagnostics.backends.get("dense", "unknown"),
        )
        return candidates, diagnostics
