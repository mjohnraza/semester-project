"""Hybrid Retrieval Engine combining BM25 keyword search and semantic vector search."""
import asyncio
import logging
from typing import Dict, List, Optional, Tuple
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.data.loader import catalog
from src.data.preprocessor import DataPreprocessor
from src.retrieval.bm25_search import BM25SearchEngine
from src.retrieval.vector_store import SemanticVectorStore
from src.retrieval.reranker import ProductReranker
from src.optimization.cache import make_cache_key, retrieval_cache
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


class HybridRetriever:
    """Orchestrates BM25 + Vector Search using Reciprocal Rank Fusion (RRF)."""

    def __init__(self, products: Optional[List[DigitalProduct]] = None, rrf_k: int = 60):
        self.products = products or catalog.get_all()
        self.rrf_k = rrf_k
        self.bm25_engine = BM25SearchEngine(self.products)
        self.vector_store = SemanticVectorStore(self.products)
        self.reranker = ProductReranker()

    def reload(self, products: Optional[List[DigitalProduct]] = None) -> None:
        """Re-index when new products are crawled or added."""
        self.products = products or catalog.get_all()
        self.bm25_engine = BM25SearchEngine(self.products)
        self.vector_store = SemanticVectorStore(self.products)
        # A catalog change invalidates every retrieval result derived from it.
        retrieval_cache.clear()

    @trace_agent_execution(agent_name="HybridRetriever", event_type="hybrid_retrieval")
    async def retrieve(
        self,
        query: UserQuery,
        candidate_pool_size: int = 15,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Execute hybrid search using Reciprocal Rank Fusion (RRF) then rerank."""
        user_text = query.raw_query

        # 0. Relevance gate: stopword-free query terms must overlap at least one
        # document term. Without this, RRF surfaced five products for an
        # unrelated query that only matched a stopword.
        query_terms = set(self.bm25_engine.tokenize(user_text))
        if not query_terms:
            logger.info("Hybrid retrieval skipped: query has no content terms.")
            return []

        # Layer 6: cache the intermediate retrieval result for this query/catalog.
        cache_key = make_cache_key(
            "retrieval",
            query.model_dump(mode="json"),
            candidate_pool_size,
            query.top_k,
            self.rrf_k,
            tuple(product.id for product in self.products),
        )
        cached = retrieval_cache.get(cache_key)
        if cached is not None:
            by_id = {product.id: product for product in self.products}
            return [(by_id[pid], score) for pid, score in cached if pid in by_id]

        # Layer 5: sparse and dense retrieval are independent; run them together.
        bm25_results, vector_results = await asyncio.gather(
            asyncio.to_thread(self.bm25_engine.search, user_text, candidate_pool_size),
            asyncio.to_thread(self.vector_store.search, user_text, candidate_pool_size),
        )

        # 3. Reciprocal Rank Fusion
        rrf_scores: Dict[str, float] = {}
        product_map: Dict[str, DigitalProduct] = {}

        # Merge BM25 ranks
        for rank, (prod, _) in enumerate(bm25_results):
            product_map[prod.id] = prod
            rrf_scores[prod.id] = rrf_scores.get(prod.id, 0.0) + (1.0 / (self.rrf_k + rank + 1))

        # Merge Vector ranks
        for rank, (prod, _) in enumerate(vector_results):
            product_map[prod.id] = prod
            rrf_scores[prod.id] = rrf_scores.get(prod.id, 0.0) + (1.0 / (self.rrf_k + rank + 1))

        # Sort combined candidates
        sorted_rrf = sorted(rrf_scores.items(), key=lambda x: x[1], reverse=True)
        max_rrf = sorted_rrf[0][1] if sorted_rrf else 1.0

        fused_candidates: List[Tuple[DigitalProduct, float]] = [
            (product_map[pid], score / max_rrf) for pid, score in sorted_rrf
        ]

        # Relevance gate: keep only candidates that share a real content term
        # with the query, so lexical near-misses do not become recommendations.
        relevant_candidates: List[Tuple[DigitalProduct, float]] = []
        for product, fused_score in fused_candidates:
            document_terms = set(
                self.bm25_engine.tokenize(DataPreprocessor.create_searchable_document(product))
            )
            if query_terms & document_terms:
                relevant_candidates.append((product, fused_score))

        if not relevant_candidates:
            logger.info("Hybrid retrieval found no relevant match for '%s'.", user_text)
            return []

        # 4. Heuristic reranking with hard & soft constraints
        final_ranked = self.reranker.rerank(relevant_candidates, query, top_k=query.top_k)
        retrieval_cache.set(cache_key, [(product.id, score) for product, score in final_ranked])
        logger.info(f"Hybrid retrieval finished: retrieved {len(final_ranked)} products for '{user_text}'")
        return final_ranked
