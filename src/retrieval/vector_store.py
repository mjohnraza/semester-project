"""Dense semantic vector store with cosine similarity retrieval."""
import logging
import numpy as np
from typing import List, Optional, Tuple
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from src.models.product import DigitalProduct
from src.data.preprocessor import DataPreprocessor

logger = logging.getLogger(__name__)


class SemanticVectorStore:
    """In-memory vector store computing dense embeddings and cosine similarity."""

    def __init__(self, products: List[DigitalProduct]):
        self.products = products
        self.documents = [DataPreprocessor.create_searchable_document(p) for p in products]
        self.vectorizer: Optional[TfidfVectorizer] = None
        self.doc_vectors: Optional[np.ndarray] = None
        self._build_index()

    def _build_index(self) -> None:
        """Fit vectorizer and precompute document vectors."""
        if not self.documents:
            return
        
        self.vectorizer = TfidfVectorizer(
            ngram_range=(1, 2),
            sublinear_tf=True,
            stop_words="english",
            max_features=5000,
        )
        self.doc_vectors = self.vectorizer.fit_transform(self.documents).toarray()
        logger.info(f"Vector store indexed {len(self.documents)} products with dimension {self.doc_vectors.shape[1]}")

    def search(self, query: str, top_k: int = 10) -> List[Tuple[DigitalProduct, float]]:
        """Return top_k products matching query by semantic cosine similarity."""
        if self.vectorizer is None or self.doc_vectors is None or len(self.products) == 0:
            return []

        query_vec = self.vectorizer.transform([query]).toarray()
        similarities = cosine_similarity(query_vec, self.doc_vectors)[0]

        scored = [(self.products[i], float(similarities[i])) for i in range(len(self.products))]
        scored.sort(key=lambda x: x[1], reverse=True)

        return [item for item in scored[:top_k] if item[1] > 0.0]
