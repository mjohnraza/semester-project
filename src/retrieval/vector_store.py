"""Vector store with optional dense sentence embeddings and cosine similarity.

The backend is explicit: when ``sentence-transformers`` is installed (or the
``[embeddings]`` extra is), documents are encoded as real dense vectors. When it
is not, the store falls back to TF-IDF lexical vectors and says so through
``backend_name`` rather than claiming dense semantics.
"""
import logging
from typing import List, Optional, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

from src.config import settings
from src.data.preprocessor import DataPreprocessor
from src.models.product import DigitalProduct
from src.optimization.cache import embedding_cache, make_cache_key

logger = logging.getLogger(__name__)

try:  # pragma: no cover - optional dependency
    from sentence_transformers import SentenceTransformer  # type: ignore
except Exception:  # noqa: BLE001 - optional import
    SentenceTransformer = None  # type: ignore


class SemanticVectorStore:
    """In-memory vector store computing document vectors and cosine similarity."""

    def __init__(self, products: List[DigitalProduct]):
        self.products = products
        self.documents = [DataPreprocessor.create_searchable_document(p) for p in products]
        self.vectorizer: Optional[TfidfVectorizer] = None
        self.doc_vectors: Optional[np.ndarray] = None
        self._encoder = None
        self.backend_name = "tfidf"
        self._corpus_key = make_cache_key("corpus", tuple(product.id for product in products))
        self._build_index()

    def _select_backend(self) -> str:
        configured = (settings.embedding_backend or "auto").strip().lower()
        if configured == "tfidf":
            return "tfidf"
        if configured in {"auto", "sentence-transformers", "dense"}:
            return "sentence-transformers" if SentenceTransformer is not None else "tfidf"
        logger.warning("Unknown EMBEDDING_BACKEND '%s'; using tfidf.", configured)
        return "tfidf"

    def _build_index(self) -> None:
        """Fit the configured backend and precompute document vectors."""
        if not self.documents:
            return

        backend = self._select_backend()
        if backend == "sentence-transformers":
            try:
                try:
                    self._encoder = SentenceTransformer(
                        settings.embedding_model, local_files_only=True
                    )
                except Exception:
                    self._encoder = SentenceTransformer(settings.embedding_model)
                self.doc_vectors = np.asarray(
                    self._encoder.encode(self.documents, normalize_embeddings=True)
                )
                self.backend_name = "sentence-transformers"
                logger.info(
                    "Dense vector store indexed %s products with %s dimensions (%s)",
                    len(self.documents),
                    self.doc_vectors.shape[1],
                    settings.embedding_model,
                )
                return
            except Exception as exc:  # noqa: BLE001 - fall back to lexical vectors
                logger.warning(
                    "Dense embedding model '%s' unavailable (%s); using TF-IDF.",
                    settings.embedding_model,
                    exc,
                )
                self._encoder = None

        self.vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            sublinear_tf=True,
            stop_words="english",
            max_features=5000,
        )
        self.doc_vectors = self.vectorizer.fit_transform(self.documents).toarray()
        self.backend_name = "tfidf"
        logger.info(
            "Lexical vector store indexed %s products with dimension %s",
            len(self.documents),
            self.doc_vectors.shape[1],
        )

    def search(self, query: str, top_k: int = 10) -> List[Tuple[DigitalProduct, float]]:
        """Return top_k products by cosine similarity to the query."""
        if self.doc_vectors is None or len(self.products) == 0:
            return []

        # Layer 6: embedding caching avoids recomputing vectors for repeat queries.
        cache_key = make_cache_key(
            "query-embedding",
            self.backend_name,
            settings.embedding_model,
            self._corpus_key,
            query,
        )
        cached_vector = embedding_cache.get(cache_key)
        if cached_vector is not None:
            query_vector = np.asarray(cached_vector)
        elif self._encoder is not None:
            query_vector = np.asarray(self._encoder.encode([query], normalize_embeddings=True))
        elif self.vectorizer is not None:
            query_vector = self.vectorizer.transform([query]).toarray()
        else:
            return []
        embedding_cache.set(cache_key, np.asarray(query_vector))

        similarities = cosine_similarity(query_vector, self.doc_vectors)[0]
        scored = [(self.products[i], float(similarities[i])) for i in range(len(self.products))]
        scored.sort(key=lambda item: item[1], reverse=True)
        return [item for item in scored[:top_k] if item[1] > 0.0]
