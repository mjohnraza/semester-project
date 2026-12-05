"""Dense passage retrieval over crawled evidence, served by Qdrant.

Embeddings are the project's own, not a bespoke hash: the same backends as
catalog retrieval (``src/retrieval/vector_store.py``) are used here —
``sentence-transformers`` (``EMBEDDING_MODEL``, 384 dense dimensions for
all-MiniLM-L6-v2) when it is installed, otherwise the TF-IDF vectorizer fitted
on the scan's passages. The chosen backend and dimension travel back in the
trace so the UI never claims dense semantics it did not get.

Qdrant (https://qdrant.tech/, Apache-2.0, setup per https://qdrant.tech/llms.txt)
stores those vectors: ``QDRANT_URL`` + ``QDRANT_API_KEY`` for a cluster, and
Qdrant's in-process ``:memory:`` mode when neither is set. A collection is
created per vector dimension, so switching embedders never mixes spaces. Any
failure degrades to the lexical ranking and reports itself.
"""
from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer

from src.config import settings

logger = logging.getLogger(__name__)

try:  # pragma: no cover - optional dependency
    from sentence_transformers import SentenceTransformer  # type: ignore
except Exception:  # noqa: BLE001 - optional import
    SentenceTransformer = None  # type: ignore

_MODEL_CACHE: Dict[str, Any] = {}


class Embedder:
    """A fitted text embedder: sentence-transformers, else TF-IDF."""

    def __init__(self, name: str, dimension: int, encoder: Any = None, vectorizer: Any = None):
        self.name = name
        self.dimension = dimension
        self._encoder = encoder
        self._vectorizer = vectorizer

    def encode(self, texts: Iterable[str]) -> List[List[float]]:
        items = [text or "" for text in texts]
        if not items:
            return []
        if self._encoder is not None:
            vectors = self._encoder.encode(items, normalize_embeddings=True)
            return [list(map(float, vector)) for vector in np.asarray(vectors)]
        matrix = self._vectorizer.transform(items)
        return [list(map(float, row)) for row in matrix.toarray()]

    def encode_one(self, text: str) -> List[float]:
        return self.encode([text])[0]


def _dense_encoder() -> Optional[Any]:
    """Load ``EMBEDDING_MODEL`` once per process, offline first."""
    if SentenceTransformer is None:
        return None
    model_name = settings.embedding_model
    if model_name in _MODEL_CACHE:
        return _MODEL_CACHE[model_name]
    try:
        try:
            encoder = SentenceTransformer(model_name, local_files_only=True)
        except Exception:  # noqa: BLE001 - not cached yet, allow a download
            encoder = SentenceTransformer(model_name)
    except Exception as exc:  # noqa: BLE001 - no model on this machine
        logger.warning("Embedding model '%s' unavailable (%s); using TF-IDF.", model_name, exc)
        return None
    _MODEL_CACHE[model_name] = encoder
    return encoder


def build_embedder(corpus: List[str]) -> Embedder:
    """Fit the configured embedding backend on the scan's own passages."""
    configured = (settings.embedding_backend or "auto").strip().lower()
    if configured not in {"tfidf", "auto", "sentence-transformers", "dense"}:
        logger.warning("Unknown EMBEDDING_BACKEND '%s'; using tfidf.", configured)
        configured = "tfidf"

    if configured != "tfidf":
        encoder = _dense_encoder()
        if encoder is not None:
            getter = getattr(encoder, "get_embedding_dimension", None) or (
                encoder.get_sentence_embedding_dimension
            )
            dimension = int(getter() or 384)
            return Embedder("sentence-transformers", dimension, encoder=encoder)

    vectorizer = TfidfVectorizer(
        ngram_range=(1, 2),
        sublinear_tf=True,
        stop_words="english",
        max_features=5000,
    )
    matrix = vectorizer.fit_transform(corpus or [""])
    return Embedder("tfidf", int(matrix.shape[1]), vectorizer=vectorizer)


def _point_id(scan_id: str, text: str) -> int:
    """Stable 63-bit id so re-indexing the same sentence updates, never duplicates."""
    digest = uuid.uuid5(uuid.NAMESPACE_URL, f"{scan_id}:{text}").bytes
    return int.from_bytes(digest[:8], "big") >> 1


class EvidenceIndex:
    """A scan-scoped Qdrant collection of candidate passages."""

    def __init__(self, dimension: int, collection: Optional[str] = None) -> None:
        from qdrant_client import QdrantClient  # lazy: optional dependency

        self.dimension = dimension
        base = collection or settings.qdrant_collection
        self.collection = f"{base}_{dimension}"
        self.mode = "cloud" if settings.qdrant_url else "local"
        if settings.qdrant_url:
            self._client = QdrantClient(
                url=settings.qdrant_url,
                api_key=settings.qdrant_api_key or None,
                timeout=10,
            )
        else:
            self._client = QdrantClient(":memory:")
        self._ready = False

    def _ensure(self) -> None:
        if self._ready:
            return
        from qdrant_client import models

        try:
            self._client.get_collection(self.collection)
        except Exception:  # noqa: BLE001 - a missing collection is the normal first run
            self._client.create_collection(
                collection_name=self.collection,
                vectors_config=models.VectorParams(
                    size=self.dimension, distance=models.Distance.COSINE
                ),
            )
        if self.mode == "cloud":
            try:
                self._client.create_payload_index(
                    self.collection, field_name="scan_id", field_schema="keyword"
                )
            except Exception:  # noqa: BLE001 - an existing index is fine
                pass
        self._ready = True

    def index(
        self, passages: List[Dict[str, str]], scan_id: str, embedder: Embedder
    ) -> int:
        from qdrant_client import models

        self._ensure()
        texts: List[str] = []
        seen: set[str] = set()
        for passage in passages:
            text = (passage.get("text") or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            texts.append(text)
        if not texts:
            return 0
        vectors = embedder.encode(texts)
        points = [
            models.PointStruct(
                id=_point_id(scan_id, text),
                vector=vector,
                payload={
                    "text": text[:1200],
                    "url": (passage.get("url") or "")[:1000],
                    "source": (passage.get("source") or "")[:200],
                    "method": (passage.get("method") or "")[:40],
                    "scan_id": scan_id,
                },
            )
            for text, vector, passage in zip(
                texts,
                vectors,
                [p for p in passages if (p.get("text") or "").strip()],
            )
        ]
        self._client.upsert(self.collection, points=points)
        return len(points)

    def search(self, query: str, scan_id: str, limit: int, embedder: Embedder) -> Dict[str, float]:
        """Return ``{passage text: cosine similarity}`` for the nearest passages."""
        from qdrant_client import models

        self._ensure()
        response = self._client.query_points(
            self.collection,
            query=embedder.encode_one(query),
            query_filter=models.Filter(
                must=[models.FieldCondition(key="scan_id", match=models.MatchValue(value=scan_id))]
            ),
            limit=max(1, limit),
            with_payload=True,
        )
        return {
            str(hit.payload.get("text") or ""): float(hit.score)
            for hit in response.points
            if hit.payload
        }


def rank_passages(
    passages: List[Dict[str, str]], query: str
) -> Tuple[Dict[str, float], Dict[str, Any]]:
    """Score every passage against the query through Qdrant.

    Returns ``(scores, info)``. Empty scores mean "no vector store available":
    the caller keeps its lexical ordering and reports ``vector_store: lexical``.
    """
    info: Dict[str, Any] = {
        "vector_store": "lexical",
        "embedder": "none",
        "dimension": 0,
        "passages": len(passages),
        "mode": "none",
    }
    if not settings.qdrant_enabled or not passages:
        return {}, info
    try:
        embedder = build_embedder([p.get("text") or "" for p in passages])
        info.update(
            {
                "embedder": embedder.name,
                "dimension": embedder.dimension,
                "mode": "cloud" if settings.qdrant_url else "local",
            }
        )
        index = EvidenceIndex(embedder.dimension)
        scan_id = uuid.uuid4().hex
        info["indexed"] = index.index(passages, scan_id, embedder)
        scores = index.search(query, scan_id, limit=max(1, len(passages)), embedder=embedder)
        if scores:
            info["vector_store"] = "qdrant"
        return scores, info
    except Exception as exc:  # noqa: BLE001 - retrieval is an enhancement, not a dependency
        logger.info("Qdrant evidence retrieval unavailable, ranking lexically: %s", exc)
        return {}, info
