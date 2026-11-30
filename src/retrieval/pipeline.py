"""Staged retrieval pipeline for digital product candidates.

The pipeline is deliberately explicit, so every candidate that reaches the
ranker can be traced back to a stage:

1. **Query preparation** — normalize the prompt and expand a small, curated
   synonym map (``scraping`` -> ``crawler``, ``apm`` -> ``observability`` ...)
   so sparse and dense search see the vocabulary the catalog uses.
2. **Candidate generation** — BM25 and semantic vector search run concurrently
   over the same catalog snapshot.
3. **Fusion** — weighted Reciprocal Rank Fusion (RRF) of both ranked lists.
4. **Deduplication** — the same product (by id or normalized name) is kept once,
   under its best fused score.
5. **Relevance gate** — a candidate must share a content term with the query
   (after expansion) or match a product name exactly, so lexical near-misses
   never become recommendations.
6. **Constraint-aware reranking** — category, budget, required features,
   popularity and verification are scored by :class:`ProductReranker`.
7. **Diversity selection** — maximal marginal relevance keeps near-duplicate
   products from filling every slot.

Each stage records counts and latency in :class:`RetrievalDiagnostics`.
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, List, Optional, Sequence, Tuple

from src.data.preprocessor import DataPreprocessor
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.retrieval.bm25_search import BM25SearchEngine
from src.retrieval.reranker import ProductReranker
from src.retrieval.vector_store import SemanticVectorStore

logger = logging.getLogger(__name__)

# Curated vocabulary bridges between how users phrase a need and how catalog
# documents phrase it. Expansion is additive: the original query is kept intact.
QUERY_SYNONYMS: Dict[str, Tuple[str, ...]] = {
    "apm": ("monitoring", "observability"),
    "monitoring": ("observability", "apm"),
    "observability": ("monitoring", "apm"),
    "scrape": ("crawler", "scraping", "extract"),
    "scraper": ("crawler", "scraping", "extract"),
    "scraping": ("crawler", "extract", "web"),
    "crawl": ("scraper", "scraping", "web"),
    "crawler": ("scraping", "extract", "web"),
    "vector": ("embedding", "semantic", "similarity"),
    "embeddings": ("vector", "semantic"),
    "llm": ("language", "model", "ai"),
    "rag": ("retrieval", "embedding", "vector"),
    "ci": ("continuous", "integration", "pipeline"),
    "testing": ("test", "qa", "automation"),
    "database": ("db", "storage", "store"),
    "auth": ("authentication", "identity", "login"),
    "analytics": ("metrics", "tracking", "insights"),
    "cheap": ("free", "open source", "freemium"),
    "cheapest": ("free", "open source", "lowest price"),
    "affordable": ("free", "freemium", "budget"),
    "free": ("open source", "free tier", "no cost"),
    "price": ("pricing", "cost", "budget"),
    "pricing": ("price", "cost", "tier"),
    "budget": ("affordable", "cheap", "free"),
}

_WHITESPACE_RE = re.compile(r"\s+")


def _normalize_name(name: str) -> str:
    """Case/punctuation-insensitive product name key used for deduplication."""
    return re.sub(r"[^a-z0-9]", "", name.lower())


@dataclass(frozen=True)
class PreparedQuery:
    """The query as the retrieval backends will see it."""

    original: str
    expanded: str
    terms: FrozenSet[str]
    synonyms_applied: Tuple[str, ...] = ()


@dataclass
class RetrievalStageTrace:
    """One pipeline stage's candidate counts and latency."""

    stage: str
    candidates_in: int
    candidates_out: int
    elapsed_ms: float
    note: str = ""


@dataclass
class RetrievalDiagnostics:
    """Audit trail for one retrieval run."""

    query: str
    expanded_query: str
    backends: Dict[str, str] = field(default_factory=dict)
    synonyms_applied: List[str] = field(default_factory=list)
    stages: List[RetrievalStageTrace] = field(default_factory=list)
    from_cache: bool = False

    @property
    def candidate_count(self) -> int:
        return self.stages[-1].candidates_out if self.stages else 0

    def stage_names(self) -> List[str]:
        return [trace.stage for trace in self.stages]

    def as_dict(self) -> Dict[str, object]:
        return {
            "query": self.query,
            "expanded_query": self.expanded_query,
            "backends": dict(self.backends),
            "synonyms_applied": list(self.synonyms_applied),
            "from_cache": self.from_cache,
            "candidate_count": self.candidate_count,
            "stages": [
                {
                    "stage": trace.stage,
                    "in": trace.candidates_in,
                    "out": trace.candidates_out,
                    "elapsed_ms": round(trace.elapsed_ms, 3),
                    "note": trace.note,
                }
                for trace in self.stages
            ],
        }


class RetrievalPipeline:
    """Runs the full multi-stage retrieval pipeline over a product catalog."""

    def __init__(
        self,
        products: Sequence[DigitalProduct],
        *,
        bm25_engine: Optional[BM25SearchEngine] = None,
        vector_store: Optional[SemanticVectorStore] = None,
        reranker: Optional[ProductReranker] = None,
        rrf_k: int = 60,
        sparse_weight: float = 1.0,
        dense_weight: float = 1.0,
        diversity_lambda: float = 0.85,
        synonyms: Optional[Dict[str, Tuple[str, ...]]] = None,
    ):
        self.products = list(products)
        self.rrf_k = rrf_k
        self.sparse_weight = sparse_weight
        self.dense_weight = dense_weight
        self.diversity_lambda = diversity_lambda
        self.synonyms = QUERY_SYNONYMS if synonyms is None else synonyms
        self.bm25_engine = bm25_engine or BM25SearchEngine(self.products)
        self.vector_store = vector_store or SemanticVectorStore(self.products)
        self.reranker = reranker or ProductReranker()
        # Document terms are query-independent: tokenize once, not per candidate.
        self._document_terms: Dict[str, FrozenSet[str]] = {
            product.id: frozenset(
                self.bm25_engine.tokenize(DataPreprocessor.create_searchable_document(product))
            )
            for product in self.products
        }

    # ---------------------------------------------------------------- query
    def prepare_query(self, query: UserQuery) -> PreparedQuery:
        """Normalize the prompt and append catalog vocabulary synonyms."""
        original = _WHITESPACE_RE.sub(" ", query.raw_query or "").strip()
        if not original:
            return PreparedQuery(original="", expanded="", terms=frozenset())

        expansions: List[str] = []
        applied: List[str] = []
        for token in self.bm25_engine.tokenize(original):
            for synonym in self.synonyms.get(token, ()):
                if synonym not in expansions:
                    expansions.append(synonym)
            if self.synonyms.get(token):
                applied.append(token)

        expanded = " ".join([original, *expansions]).strip()
        terms = frozenset(self.bm25_engine.tokenize(expanded))
        return PreparedQuery(
            original=original,
            expanded=expanded,
            terms=terms,
            synonyms_applied=tuple(dict.fromkeys(applied)),
        )

    # -------------------------------------------------------------- stages
    async def run(
        self,
        query: UserQuery,
        candidate_pool_size: int = 15,
        top_k: Optional[int] = None,
    ) -> Tuple[List[Tuple[DigitalProduct, float]], RetrievalDiagnostics]:
        """Execute every stage and return fused, reranked, diverse candidates."""
        limit = top_k or query.top_k
        prepared = self.prepare_query(query)
        diagnostics = RetrievalDiagnostics(
            query=prepared.original,
            expanded_query=prepared.expanded,
            backends={
                "sparse": "bm25",
                "dense": self.vector_store.backend_name,
            },
            synonyms_applied=list(prepared.synonyms_applied),
        )

        if not prepared.terms:
            diagnostics.stages.append(
                RetrievalStageTrace("query_preparation", 0, 0, 0.0, "no content terms")
            )
            return [], diagnostics

        if not self.products:
            diagnostics.stages.append(
                RetrievalStageTrace("query_preparation", 0, 0, 0.0, "empty catalog")
            )
            return [], diagnostics

        pool_size = max(limit, min(len(self.products), candidate_pool_size))

        started = time.perf_counter()
        bm25_results, vector_results = await asyncio.gather(
            asyncio.to_thread(self.bm25_engine.search, prepared.expanded, pool_size),
            asyncio.to_thread(self.vector_store.search, prepared.expanded, pool_size),
        )
        diagnostics.stages.append(
            RetrievalStageTrace(
                "candidate_generation",
                0,
                len({product.id for product, _ in bm25_results} | {p.id for p, _ in vector_results}),
                (time.perf_counter() - started) * 1000.0,
                f"sparse={len(bm25_results)} dense={len(vector_results)}",
            )
        )

        started = time.perf_counter()
        fused = self._fuse(bm25_results, vector_results, prepared.original)
        diagnostics.stages.append(
            RetrievalStageTrace(
                "fusion", len(bm25_results) + len(vector_results), len(fused),
                (time.perf_counter() - started) * 1000.0, f"rrf_k={self.rrf_k}",
            )
        )

        started = time.perf_counter()
        deduped = self._dedupe(fused)
        diagnostics.stages.append(
            RetrievalStageTrace(
                "deduplication", len(fused), len(deduped),
                (time.perf_counter() - started) * 1000.0,
                f"removed={len(fused) - len(deduped)}",
            )
        )

        started = time.perf_counter()
        relevant = self._relevance_gate(deduped, prepared)
        diagnostics.stages.append(
            RetrievalStageTrace(
                "relevance_gate", len(deduped), len(relevant),
                (time.perf_counter() - started) * 1000.0,
            )
        )
        if not relevant:
            logger.info("Retrieval pipeline found no relevant match for '%s'.", prepared.original)
            return [], diagnostics

        started = time.perf_counter()
        reranked = self.reranker.rerank(relevant, query, top_k=min(len(relevant), 50))
        diagnostics.stages.append(
            RetrievalStageTrace(
                "rerank", len(relevant), len(reranked),
                (time.perf_counter() - started) * 1000.0,
            )
        )

        started = time.perf_counter()
        selected = self._select_diverse(reranked, limit)
        diagnostics.stages.append(
            RetrievalStageTrace(
                "diversity", len(reranked), len(selected),
                (time.perf_counter() - started) * 1000.0,
                f"lambda={self.diversity_lambda}",
            )
        )
        return selected, diagnostics

    # ------------------------------------------------------------- helpers
    def _fuse(
        self,
        bm25_results: Sequence[Tuple[DigitalProduct, float]],
        vector_results: Sequence[Tuple[DigitalProduct, float]],
        query_text: str,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Weighted RRF over both backends with an exact product-name boost."""
        scores: Dict[str, float] = {}
        products: Dict[str, DigitalProduct] = {}

        for weight, results in (
            (self.sparse_weight, bm25_results),
            (self.dense_weight, vector_results),
        ):
            for rank, (product, _score) in enumerate(results):
                products[product.id] = product
                scores[product.id] = scores.get(product.id, 0.0) + weight / (
                    self.rrf_k + rank + 1
                )

        query_key = _normalize_name(query_text)
        for product_id, product in products.items():
            name_key = _normalize_name(product.name)
            if len(name_key) >= 4 and name_key in query_key:
                scores[product_id] += 0.15

        ordered = sorted(scores.items(), key=lambda item: item[1], reverse=True)
        max_score = ordered[0][1] if ordered else 1.0
        return [(products[pid], score / max_score) for pid, score in ordered]

    @staticmethod
    def _dedupe(
        candidates: Sequence[Tuple[DigitalProduct, float]],
    ) -> List[Tuple[DigitalProduct, float]]:
        """Keep one entry per id and per normalized product name."""
        seen_ids: set[str] = set()
        seen_names: set[str] = set()
        unique: List[Tuple[DigitalProduct, float]] = []
        for product, score in candidates:
            name_key = _normalize_name(product.name) or product.id
            if product.id in seen_ids or name_key in seen_names:
                continue
            seen_ids.add(product.id)
            seen_names.add(name_key)
            unique.append((product, score))
        return unique

    def _document_tokens(self, product: DigitalProduct) -> FrozenSet[str]:
        cached = self._document_terms.get(product.id)
        if cached is not None:
            return cached
        return frozenset(
            self.bm25_engine.tokenize(DataPreprocessor.create_searchable_document(product))
        )

    def _relevance_gate(
        self,
        candidates: Sequence[Tuple[DigitalProduct, float]],
        prepared: PreparedQuery,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Drop candidates that share no content term and are not an exact name match."""
        query_key = _normalize_name(prepared.original)
        relevant: List[Tuple[DigitalProduct, float]] = []
        for product, score in candidates:
            name_key = _normalize_name(product.name)
            if len(name_key) >= 4 and name_key in query_key:
                relevant.append((product, score))
                continue
            if prepared.terms & self._document_tokens(product):
                relevant.append((product, score))
        return relevant

    def _select_diverse(
        self,
        ranked: Sequence[Tuple[DigitalProduct, float]],
        top_k: int,
    ) -> List[Tuple[DigitalProduct, float]]:
        """Maximal marginal relevance: relevance minus redundancy with chosen items."""
        if len(ranked) <= top_k:
            return list(ranked)

        remaining = list(ranked)
        selected: List[Tuple[DigitalProduct, float]] = []
        selected_tokens: List[FrozenSet[str]] = []

        while remaining and len(selected) < top_k:
            best_index = 0
            best_value = float("-inf")
            for index, (product, score) in enumerate(remaining):
                tokens = self._document_tokens(product)
                redundancy = 0.0
                for chosen in selected_tokens:
                    union = len(tokens | chosen)
                    if union:
                        redundancy = max(redundancy, len(tokens & chosen) / union)
                value = self.diversity_lambda * score - (1.0 - self.diversity_lambda) * redundancy
                if value > best_value:
                    best_value = value
                    best_index = index
            product, score = remaining.pop(best_index)
            selected.append((product, score))
            selected_tokens.append(self._document_tokens(product))

        return selected
