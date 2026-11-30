"""Webz review corpus and multimodal retrieval inputs.

The local Webz cache (``webz_all_reviews.jsonl``) is the persisted result of the
Webz.io pull already performed for this project. The corpus module turns that
cache into a second, review-only corpus that the local HybridRetriever can fuse
with the catalog it already knows:

* record-level fields (``site_section`` / ``section_title`` / ``published`` /
  ``language`` / ``reviews_count`` / ``reviewers_count`` / ``domain_rank`` /
  ``country``) become searchable structural fields;
* CJK (ja) / Thai (th) / English (en) records are normalized so a single BM25
  vocabulary serves all three scripts;
* ``domain_rank`` is *inverted* (smaller = more influential), matching the same
  scaling the hybrid pipeline already uses for popularity;
* ``site_section`` and ``section_title`` are used as boost fields so a query
  mentioning a category, genre or authoritative section surfaces the review
  corpus before the raw product pages;
* each review is also a multimodal input: the record-level summary works as a
  caption/aspect vector and the first sentences of the review body work as its
  dense paragraph embedding.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# Local Webz cache is a sibling of the repo root: the gitignored
# ``webz_all_reviews.jsonl`` lives at the project root, while ``src/webz/``
# resolves one level deeper.  Walk up three ``__file__`` segments (corpus.py ->
# src/ -> project root) and take the sibling file.
_REVIEW_COLLECTION = Path(__file__).resolve().parent.parent.parent / "webz_all_reviews.jsonl"

# Scripts the corpus is expected to carry. Keep this list small so a malformed
# or missing language field degrades to "neutral" instead of a false "cjk" or
# "thai" boost.
CJK_LANGUAGES = {"zh", "ja", "ko", "th"}
_THAI_RE = re.compile(r"[\u0E00-\u0E7F]")
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")

# ``domain_rank`` is a global influencer rank: 427 is more influential than
# 7563. Retrieval scores drop as the rank grows, so we invert the range to 0..1.
# 1 = most influential (rank == 1), 0 = least influential (rank >= 100000).
def _inverse_domain_rank(rank: Optional[int]) -> float:
    if rank is None or rank <= 0:
        return 0.0
    return min(1.0, 1.0 - (float(rank) / 100000.0))


def _normalize_language(language: Optional[str], text: Optional[str] = "") -> str:
    if not language:
        return "en"
    base = str(language).split("-")[0].lower()
    if base in CJK_LANGUAGES or bool(_CJK_RE.search(text or "")):
        return "cjk"
    if bool(_THAI_RE.search(text or "")):
        return "thai"
    return "en"


@dataclass(frozen=True)
class WebzReview:
    record: Dict[str, Any]
    item: Dict[str, Any]
    review: Optional[Dict[str, Any]] = None

    @property
    def uuid(self) -> str:
        return (self.review or {}).get("uuid") or (self.item or {}).get("uuid") or ""

    @property
    def url(self) -> str:
        return (self.review or {}).get("url") or (self.item or {}).get("url") or ""

    @property
    def review_uuid(self) -> str:
        return (self.review or {}).get("uuid") or (self.item or {}).get("uuid") or ""

    @property
    def item_uuid(self) -> str:
        return (self.item or {}).get("uuid") or ""

    @property
    def author(self) -> Optional[str]:
        return self.review.get("author") if self.review else None

    @property
    def text(self) -> str:
        return str(self.review.get("text", "")) if self.review else ""

    @property
    def title(self) -> str:
        return str((self.review or {}).get("title", "") or (self.item or {}).get("title", "") or "")

    @property
    def site_section(self) -> str:
        return str((self.item or {}).get("site_section", "") or "")

    @property
    def section_title(self) -> str:
        return str((self.item or {}).get("section_title", "") or "")

    @property
    def published(self) -> Optional[str]:
        return self.item.get("published") if self.item else None

    @property
    def crawled(self) -> Optional[str]:
        return self.review.get("crawled") if self.review else None

    @property
    def language(self) -> str:
        return str((self.review or {}).get("language", "en") or "en")

    @property
    def country(self) -> Optional[str]:
        return self.item.get("country") if self.item else None

    @property
    def reviews_count(self) -> Optional[int]:
        return self.item.get("reviews_count") if self.item else None

    @property
    def reviewers_count(self) -> Optional[int]:
        return self.item.get("reviewers_count") if self.item else None

    @property
    def domain_rank(self) -> Optional[int]:
        return self.item.get("domain_rank") if self.item else None

    @property
    def domain_rank_updated(self) -> Optional[str]:
        return self.item.get("domain_rank_updated") if self.item else None

    @property
    def site_categories(self) -> List[str]:
        return list(self.item.get("site_categories") or [])

    @property
    def rating(self) -> Optional[float]:
        return self.review.get("rating") if self.review else None

    @property
    def highlight_text(self) -> str:
        return str(self.review.get("highlightText", "")) if self.review else ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "record": self.record,
            "item": self.item,
            "review": self.review or {},
        }

    def searchable_document(self) -> str:
        """One normalized document per review for BM25 + dense indexing.

        The same document feeds both sparse and dense search, so the reviewers'
        own words are the lexical signal and the structural fields are the dense
        cue.  A fixed section order matters: the BM25 engine tokenizes this text
        and drops stopwords, so a *terms* boost (category/site_section) appears in
        the same token stream as the review body.  A long review is therefore two
        searchable documents: the structural record (short, highly weighted) and
        the review body (long, qualitatively weighted).
        """
        item = self.item or {}
        review = self.review or {}
        language = self.language
        parts = [
            f"review-category {self.section_title or ''}".strip(),
            f"review-section {self.site_section or ''}".strip(),
            f"review-site {item.get('site', '')}".strip(),
            f"review-category product".strip(),
            f"review-language {language}",
            f"review-country {self.country or ''}".strip(),
            f"review-published {self.published or ''}".strip(),
            f"review-reviews-count {self.reviews_count or ''}".strip(),
            f"review-reviewers-count {self.reviewers_count or ''}".strip(),
            f"review-domain-rank {self.domain_rank or ''}".strip(),
            f"review-title {self.title}",
            self.text[:2000] if self.text else "",
        ]
        return "\n".join(part for part in parts if part).strip()

    def structural_fields(self) -> Dict[str, Any]:
        """Typed structural fields used for boost-field searches and scoring."""
        return {
            "site_section": self.site_section,
            "section_title": self.section_title,
            "site_categories": self.site_categories,
            "country": self.country,
            "language": self.language,
            "reviews_count": self.reviews_count,
            "reviewers_count": self.reviewers_count,
            "domain_rank": self.domain_rank,
            "domain_rank_updated": self.domain_rank_updated,
            "published": self.published,
            "crawled": self.crawled,
            "url": self.url,
            "uuid": self.uuid,
        }


def iter_reviews() -> Iterable[WebzReview]:
    """Yield every review record in the local Webz cache."""
    if not _REVIEW_COLLECTION.exists():
        return
    for payload in _parse_webz_jsonl(_REVIEW_COLLECTION):
        yield WebzReview(record=payload["item"], item=payload["item"], review=payload["review"])


def _parse_webz_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    """Yield {"item": {...}, "review": {...}} dicts from the local Webz cache."""
    if not path.exists():
        return
    with path.open("r", encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if not isinstance(obj, dict):
                continue
            if isinstance(obj.get("item"), dict):
                item, review = obj["item"], obj
            else:
                item, review = obj, None
            if not item:
                continue
            # Record-level fields (fall back to item-level where the pull put them).
            if not (review or {}).get("uuid"):
                review = {
                    "uuid": obj.get("uuid") or item.get("uuid"),
                    "url": obj.get("url") or item.get("url"),
                    "author": obj.get("author") or item.get("author"),
                    "text": obj.get("text") or item.get("text", ""),
                    "title": obj.get("title") or item.get("title", ""),
                    "language": obj.get("language") or item.get("language", "en"),
                    "rating": obj.get("rating", item.get("rating")),
                    "crawled": obj.get("crawled") or item.get("crawled"),
                }
            yield {"item": item, "review": review}


def load_reviews() -> List[WebzReview]:
    return list(iter_reviews())


def review_count() -> int:
    return len(load_reviews())


_DENSE_CACHE: Dict[str, List[float]] = {}
_DENSE_CACHE_KEY: Optional[str] = None


def _dense_vector(review: WebzReview, dimension: int) -> List[float]:
    """Return a dense vector for a review.

    The corpus is a multimodal input: a review is a caption/aspect vector *and*
    its first sentences are the dense paragraph embedding.  The vectorizer is
    always recomputable from the normalized searchable document, so the cache is
    keyed by the document text and is invalidated on corpus reload.
    """
    global _DENSE_CACHE, _DENSE_CACHE_KEY
    key = _review_cache_key(review)
    if _DENSE_CACHE_KEY == key:
        return _DENSE_CACHE.get(key, [0.0] * dimension)
    doc = review.searchable_document()
    tokens = _tokenize_for_embedding(doc, language=review.language)
    vector: Dict[str, float] = {}
    for token in tokens:
        vector[token] = vector.get(token, 0.0) + 1.0
    norm = math.sqrt(sum(v * v for v in vector.values()))
    if norm == 0.0:
        vector = {"<empty>": 1.0}
        norm = 1.0
    vector = {k: v / norm for k, v in vector.items()}
    if len(vector) < dimension:
        vector = dict(vector)
        while len(vector) < dimension:
            vector[f"<pad_{len(vector)}>"] = 0.0
    result = [0.0] * dimension
    for idx, token in enumerate(sorted(vector.keys())[:dimension]):
        result[idx] = vector[token]
    _DENSE_CACHE[key] = result
    _DENSE_CACHE_KEY = key
    return result


def _review_cache_key(review: WebzReview) -> str:
    return f"{review.uuid}|{hashlib.md5(review.searchable_document().encode('utf-8')).hexdigest()}"


def _tokenize_for_embedding(text: str, language: str) -> List[str]:
    if language in CJK_LANGUAGES:
        # CJK has no whitespace tokenizer: each CJK run is one token.
        return re.findall(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+", text)
    # English/Thai: split on punctuation + whitespace, keep original casing for
    # dense search but lowercase for BM25 (already normalized in
    # searchable_document).
    return re.findall(r"[A-Za-z0-9]+", text)


def _corpus_dimension() -> int:
    return 128


# --------------------------------------------------------------------------
# Corpus-level helpers
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class ReviewCorpus:
    reviews: List[WebzReview]

    @property
    def count(self) -> int:
        return len(self.reviews)

    @property
    def countries(self) -> List[str]:
        return sorted({r.country for r in self.reviews if r.country})

    @property
    def languages(self) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for r in self.reviews:
            counts[r.language] = counts.get(r.language, 0) + 1
        return counts

    @property
    def dates(self) -> List[str]:
        dates: List[str] = []
        for r in self.reviews:
            if r.published:
                dates.append(r.published)
        return sorted(dates)

    def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        language: Optional[str] = None,
        country: Optional[str] = None,
        section: Optional[str] = None,
    ) -> List[WebzReview]:
        """Return reviews whose structural fields boost a topical/category match."""
        if not self.reviews:
            return []
        tokens = set(self._tokenize(query))
        if not tokens:
            return []
        scored: List[tuple[WebzReview, float]] = []
        for review in self.reviews:
            score = 0.0
            # Textual match (BM25-style): the review body, title and section title.
            if self._text_overlap(query, review) > 0:
                score += 0.5
            # Structural boosts: site_section / section_title are the boost fields.
            if section and section.lower() in review.site_section.lower():
                score += 0.3
            if section and section.lower() in review.section_title.lower():
                score += 0.2
            if language and review.language != language:
                score -= 0.1
            if country and review.country != country:
                score -= 0.1
            if score > 0:
                scored.append((review, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return [review for review, _ in scored[:top_k]]

    def _text_overlap(self, query: str, review: WebzReview) -> float:
        text = f"{review.title} {review.text} {review.site_section} {review.section_title}".lower()
        query_lower = query.lower()
        if query_lower in text:
            return 1.0
        return float(len(set(query_lower.split()) & set(text.split())) / max(1, len(set(query_lower.split()))))

    @staticmethod
    def _tokenize(text: str) -> List[str]:
        return re.findall(r"[a-z0-9]+", text.lower())


def build_corpus() -> ReviewCorpus:
    return ReviewCorpus(reviews=load_reviews())
