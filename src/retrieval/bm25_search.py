"""BM25 Keyword Search Index for digital products."""
import re
from typing import List, Tuple
from rank_bm25 import BM25Okapi
from src.models.product import DigitalProduct
from src.data.preprocessor import DataPreprocessor


class BM25SearchEngine:
    """Keyword search using Okapi BM25 algorithm."""

    def __init__(self, products: List[DigitalProduct]):
        self.products = products
        self.corpus = [DataPreprocessor.create_searchable_document(p) for p in products]
        self.tokenized_corpus = [self._tokenize(doc) for doc in self.corpus]
        self.bm25 = BM25Okapi(self.tokenized_corpus) if self.tokenized_corpus else None

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        """Simple alphanumeric tokenizer."""
        return re.findall(r"\b\w+\b", text.lower())

    def search(self, query: str, top_k: int = 10) -> List[Tuple[DigitalProduct, float]]:
        """Return top_k products matching query with normalized BM25 score."""
        if not self.bm25 or not self.products:
            return []

        tokens = self._tokenize(query)
        if not tokens:
            return []

        raw_scores = self.bm25.get_scores(tokens)
        max_score = max(raw_scores) if max(raw_scores) > 0 else 1.0

        scored_products = []
        for prod, score in zip(self.products, raw_scores):
            normalized_score = float(score / max_score) if max_score > 0 else 0.0
            if normalized_score > 0.01:
                scored_products.append((prod, normalized_score))

        scored_products.sort(key=lambda x: x[1], reverse=True)
        return scored_products[:top_k]
