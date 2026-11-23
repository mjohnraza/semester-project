"""Hybrid Retrieval Engine combining BM25 keyword search and semantic vector search."""
import logging
from typing import Dict, List, Optional, Tuple
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.data.loader import catalog
from src.retrieval.bm25_search import BM25SearchEngine
from src.retrieval.vector_store import SemanticVectorStore
from src.retrieval.reranker import ProductReranker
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

    @trace_agent_execution(agent_name="HybridRetriever", event_type="hybrid_retrieval")
    async def retrieve(
        self,
        query: UserQuery,
        candidate_pool_size: int = 15,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Execute hybrid search using Reciprocal Rank Fusion (RRF) then rerank."""
        user_text = query.raw_query
        
        # 1. Sparse keyword retrieval
        bm25_results = self.bm25_engine.search(user_text, top_k=candidate_pool_size)
        
        # 2. Dense semantic retrieval
        vector_results = self.vector_store.search(user_text, top_k=candidate_pool_size)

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

        # 4. Neural/Heuristic Reranking with hard & soft constraints
        final_ranked = self.reranker.rerank(fused_candidates, query, top_k=query.top_k)
        logger.info(f"Hybrid retrieval finished: retrieved {len(final_ranked)} products for '{user_text}'")
        return final_ranked
