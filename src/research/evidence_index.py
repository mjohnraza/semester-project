"""Qdrant-backed passage retrieval for the customer-research loop.

Qdrant (https://qdrant.tech/) is the open-source vector search engine used here
to rank the sentences collected from crawled pages *against the brief* before
any of them can become a profile field. Setup follows https://qdrant.tech/llms.txt:

* ``QDRANT_URL`` + ``QDRANT_API_KEY`` point at a Qdrant cluster (REST/gRPC over
  HTTPS with the ``api-key`` header) or a self-hosted instance;
* with neither variable set the client runs Qdrant's local mode (``:memory:``),
  the same engine embedded in the Python process — no Docker, no server and no
  network call, so the retrieval step works on a laptop and in tests.

Vectors come from a deterministic feature-hashing embedder (no model download),
so the ranking is reproducible offline. Every failure — missing client, dead
cluster, bad key — degrades to the lexical ranking the draft already had
instead of failing the research.
"""
from __future__ import annotations

import hashlib
import logging
import math
import re
import uuid
from typing import Any, Dict, Iterable, List, Optional

from src.config import settings

logger = logging.getLogger(__name__)

# Small on purpose: the hashing embedder trades vocabulary size for zero setup.
VECTOR_SIZE = 256
_WORD = re.compile(r"[a-z][a-z'-]{2,}")
_SUFFIXES = ("ing", "ed", "es", "s")


def _stem(token: str) -> str:
    """Crude suffix strip so invoice/invoices/invoicing share one bucket."""
    if token.endswith("'s"):
        token = token[:-2]
    for suffix in _SUFFIXES:
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def embed(text: str) -> List[float]:
    """Deterministic hashing vector; the same text always embeds identically."""
    vector = [0.0] * VECTOR_SIZE
    for token in (_stem(word) for word in _WORD.findall((text or "").lower())):
        digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
        bucket = int.from_bytes(digest[:4], "big") % VECTOR_SIZE
        sign = 1.0 if digest[4] % 2 else -1.0
        vector[bucket] += sign
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


def _point_id(scan_id: str, text: str) -> int:
    """Stable 63-bit id so re-indexing the same sentence updates, never duplicates."""
    digest = uuid.uuid5(uuid.NAMESPACE_URL, f"{scan_id}:{text}").bytes
    return int.from_bytes(digest[:8], "big") >> 1


class EvidenceIndex:
    """A scan-scoped Qdrant collection of candidate friction passages."""

    def __init__(self, collection: Optional[str] = None) -> None:
        from qdrant_client import QdrantClient  # lazy: optional dependency

        self.collection = collection or settings.qdrant_collection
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
                    size=VECTOR_SIZE, distance=models.Distance.COSINE
                ),
            )
        if self.mode == "cloud":
            # Filtering per scan needs the payload index on a live cluster.
            try:
                self._client.create_payload_index(
                    self.collection, field_name="scan_id", field_schema="keyword"
                )
            except Exception:  # noqa: BLE001 - an existing index is fine
                pass
        self._ready = True

    def index(self, passages: Iterable[Dict[str, Any]], scan_id: str) -> int:
        """Upsert one scan's passages. Returns how many points were written."""
        from qdrant_client import models

        self._ensure()
        points: List[Any] = []
        seen: set[str] = set()
        for passage in passages:
            text = (passage.get("text") or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            points.append(
                models.PointStruct(
                    id=_point_id(scan_id, text),
                    vector=embed(text),
                    payload={
                        "text": text[:1000],
                        "url": (passage.get("url") or "")[:1000],
                        "source": (passage.get("source") or "")[:200],
                        "scan_id": scan_id,
                    },
                )
            )
        if points:
            self._client.upsert(self.collection, points=points)
        return len(points)

    def search(self, query: str, scan_id: str, limit: int) -> Dict[str, float]:
        """Return ``{passage text: similarity}`` for the passages nearest the query."""
        from qdrant_client import models

        self._ensure()
        response = self._client.query_points(
            self.collection,
            query=embed(query),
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


def brief_similarity(passages: List[Dict[str, str]], brief: str) -> Dict[str, float]:
    """Score every passage against the brief through Qdrant.

    Empty dict means "no vector store available": the caller keeps its lexical
    ordering and the draft reports ``vector_store: "lexical"``.
    """
    if not settings.qdrant_enabled or not passages:
        return {}
    try:
        index = EvidenceIndex()
        scan_id = uuid.uuid4().hex
        index.index(passages, scan_id)
        return index.search(brief, scan_id, limit=max(1, len(passages)))
    except Exception as exc:  # noqa: BLE001 - retrieval is an enhancement, not a dependency
        logger.info("Qdrant evidence retrieval unavailable, ranking lexically: %s", exc)
        return {}
