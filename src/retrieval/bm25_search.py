"""BM25 keyword search index for digital products."""
import re
from typing import List, Tuple

from rank_bm25 import BM25Okapi

from src.data.preprocessor import DataPreprocessor
from src.models.product import DigitalProduct

# Small English stopword set: stopwords carry no product intent and previously
# let an unrelated query match every document through words such as "for".
STOPWORDS = frozenset(
    """
    a about above after again against all am an and any are as at be because been
    before being below between both but by can could did do does doing down during
    each few for from further had has have having he her here hers herself him
    himself his how i if in into is it its itself just me more most my myself no
    nor not now of off on once only or other our ours ourselves out over own same
    she should so some such than that the their theirs them themselves then there
    these they this those through to too under until up very was we were what when
    where which while who whom why will with would you your yours yourself
    yourselves need want best good top tool tools using use
    """.split()
)


class BM25SearchEngine:
    """Keyword search using the Okapi BM25 algorithm with stopword filtering."""

    def __init__(self, products: List[DigitalProduct]):
        self.products = products
        self.corpus = [DataPreprocessor.create_searchable_document(p) for p in products]
        self.tokenized_corpus = [self.tokenize(doc) for doc in self.corpus]
        self.bm25 = BM25Okapi(self.tokenized_corpus) if self.tokenized_corpus else None

    @staticmethod
    def tokenize(text: str) -> List[str]:
        """Lowercase alphanumeric tokens with stopwords removed."""
        tokens = re.findall(r"\b\w+\b", text.lower())
        return [token for token in tokens if token not in STOPWORDS and len(token) > 1]

    def search(self, query: str, top_k: int = 10) -> List[Tuple[DigitalProduct, float]]:
        """Return up to ``top_k`` products with a positive, normalized BM25 score."""
        if not self.bm25 or not self.products:
            return []

        tokens = self.tokenize(query)
        if not tokens:
            return []

        raw_scores = self.bm25.get_scores(tokens)
        max_score = max(raw_scores) if max(raw_scores) > 0 else 1.0

        scored_products: List[Tuple[DigitalProduct, float]] = []
        for product, score in zip(self.products, raw_scores):
            normalized = float(score / max_score) if max_score > 0 else 0.0
            if normalized > 0.01:
                scored_products.append((product, normalized))

        scored_products.sort(key=lambda item: item[1], reverse=True)
        return scored_products[:top_k]
