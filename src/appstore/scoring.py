"""Pure scoring rules for App Store search demand, difficulty and verdicts.

Nothing here performs network I/O: every function maps measured inputs to a
number or label so the rules can be tested with fixtures. Apple does not
publish search volume, so :func:`volume` always returns ``estimated: True`` with
its two visible components.
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Iterable, List, Optional, Sequence

CJK_LANGUAGES = {"zh", "ja", "ko", "th"}
_CJK_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\u0e00-\u0e7f]")

STOPWORDS = frozenset(
    """
    app apps application free best new pro the a an and or of for to in on with
    de du la le les el los las des di da do der die das en et y e o um uma un une
    """
    .split()
)

# Broad sibling words for single-word categories so a scan can surface the
# more specific niche within a wide theme (e.g. "health" -> "healthcare",
# "fitness", "medical", "wellness", etc.).
_SIBLING_WORDS: Dict[str, List[str]] = {
    "health": ["healthcare", "fitness", "medical", "wellness", "diet", "nutrition", "medicine", "therapy", "rehab", "care"],
    "fitness": ["health", "exercise", "training", "gym", "workout", "yoga", "running", "running", "peloton", "home gym"],
    "finance": ["investing", "budgeting", "trading", "tax", "banking", "wealth", "credit", "mortgage", "loan"],
    "education": ["learning", "school", "university", "course", "training", "tutoring", "homeschool", "language", "test prep", "literacy"],
    "productivity": ["organization", "planning", "task manager", "notes", "time management", "focus", "habit tracker", "workflow"],
    "travel": ["tourism", "booking", "flight", "hotel", "vacation", "trip", "guide", "wanderlust", "adventure"],
    "food": ["restaurant", "recipe", "cooking", "meal", "grocery", "delivery", "nutrition", "dining", "café", "bakery"],
    "music": ["audio", "podcast", "playlist", "song", "artist", "concert", "streaming", "lyrics", "mixing", "production"],
    "photography": ["camera", "photo", "imaging", "edit", "video", "lens", "shot", "portrait", "landscape", "editing"],
    "design": ["graphic", "ui", "ux", "illustration", "fashion", "art", "craft", "blueprint", "drafting", "modeling"],
    "games": ["gaming", "game", "play", "arcade", "puzzle", "adventure", "platformer", "rpg", "strategy", "casino"],
    "sports": ["fitness", "workout", "training", "gym", "running", "football", "soccer", "basketball", "baseball", "cricket", "tennis"],
    "technology": ["software", "device", "digital", "computer", "laptop", "smartphone", "ai", "ai", "tech", "gadget", "electronic"],
    "business": ["startup", "management", "corporate", "corporate", "enterprise", "sales", "marketing", "finance", "hr", "ecommerce"],
}



def is_cjk(language: str, text: str = "") -> bool:
    base = (language or "").split("-")[0].lower()
    return base in CJK_LANGUAGES or bool(_CJK_RE.search(text or ""))


def normalize_text(text: str, language: str = "en-US") -> str:
    """Lowercase, strip accents, unify dashes, collapse whitespace."""
    wide = unicodedata.normalize("NFKC", text or "")
    decomposed = unicodedata.normalize("NFD", wide)
    without_marks = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    recomposed = unicodedata.normalize("NFC", without_marks)
    lowered = recomposed.lower()
    if not is_cjk(language):
        lowered = re.sub(r"[\u2010-\u2015-]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _singular(word: str) -> str:
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def words(text: str, language: str = "en-US") -> List[str]:
    """Word list; long plural words also gain their singular form."""
    if is_cjk(language):
        return [text] if text else []
    tokens = re.findall(r"[^\W_]+", normalize_text(text, language), re.UNICODE)
    expanded: List[str] = []
    for token in tokens:
        expanded.append(token)
        singular = _singular(token)
        if singular != token:
            expanded.append(singular)
    return expanded


def _units(text: str, language: str) -> List[str]:
    """Matching units: every word reduced to its singular form."""
    if is_cjk(language):
        return [normalize_text(text, language)] if text else []
    return [_singular(token) for token in re.findall(r"[^\W_]+", normalize_text(text, language))]


def _contains_ordered(needle: Sequence[str], haystack: Sequence[str]) -> bool:
    index = 0
    for token in haystack:
        if index < len(needle) and token == needle[index]:
            index += 1
    return index == len(needle)


def relevance(
    phrase: str,
    name: str,
    subtitle: Optional[str] = "",
    language: str = "en-US",
) -> float:
    """How relevant one result app is to a phrase: 0, 0.5 or 1."""
    normalized_phrase = normalize_text(phrase, language)
    if not normalized_phrase:
        return 0.0

    normalized_name = normalize_text(name or "", language)
    combined = f"{normalized_name} {normalize_text(subtitle or '', language)}".strip()

    if is_cjk(language):
        return 1.0 if normalized_phrase in combined else 0.0

    if normalized_phrase in combined:
        return 1.0

    phrase_words = _dedupe(_units(phrase, language))
    name_words = _dedupe(_units(name or "", language))
    all_words = _dedupe(_units(combined, language))

    if len(phrase_words) > 1 and _contains_ordered(phrase_words, name_words):
        return 1.0

    if all(word in all_words for word in phrase_words):
        meaningful = [word for word in phrase_words if word not in STOPWORDS]
        if not meaningful:
            return 0.5 if all(word in name_words for word in phrase_words) else 0.0
        if any(word in name_words for word in meaningful):
            return 0.5
    return 0.0


def _dedupe(values: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    ordered: List[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            ordered.append(value)
    return ordered


def volume(
    relevance_scores: Sequence[float],
    hint_depth: Optional[int] = None,
) -> dict:
    """Estimated demand (0-100) from top-result relevance and hint depth."""
    top = list(relevance_scores)[:50]
    relevance_part = min(100.0, (sum(top) / 25.0) * 100.0)
    hint_boost = 0
    if hint_depth is not None:
        hint_boost = max(0, 30 - 2 * int(hint_depth))
    score = int(round(min(100.0, relevance_part + hint_boost)))
    return {
        "score": score,
        "relevance_component": round(relevance_part, 1),
        "hint_depth": hint_depth,
        "hint_boost": hint_boost,
        "estimated": True,
        "basis": (
            "Estimated from how many of the top 50 results target this phrase"
            + (" and how early Apple suggests it." if hint_depth is not None else ".")
        ),
    }


def median(values: Sequence[float]) -> Optional[float]:
    ordered = sorted(float(value) for value in values)
    if not ordered:
        return None
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[middle]
    return (ordered[middle - 1] + ordered[middle]) / 2


def difficulty(rating_counts: Sequence[Optional[int]], density: float = 1.0) -> Optional[float]:
    """0-100 competition score from the median rating count of the top 10."""
    usable = [int(value) for value in rating_counts[:10] if value is not None]
    if not usable:
        return None
    med = median(usable)
    if med is None:
        return None
    density = density if density > 0 else 1.0
    score = math.log10(1 + med / density) / 5 * 100
    return round(min(100.0, max(0.0, score)), 1)


def market_density(ratios: Sequence[float]) -> float:
    """Median storefront/US rating ratio, clamped to [0.001, 1]."""
    usable = [float(value) for value in ratios if value > 0]
    if len(usable) < 5:
        return 1.0
    med = median(usable)
    if med is None:
        return 1.0
    return round(min(1.0, max(0.001, med)), 4)


VERDICTS = ("unchecked", "unknown", "dead", "swap", "own", "push", "maybe", "target", "hard")


def verdict(
    *,
    checked: bool,
    volume_score: Optional[float],
    difficulty_score: Optional[float],
    rank: Optional[int] = None,
    in_listing: bool = False,
) -> str:
    """Per-phrase verdict, in the precedence order from the product spec."""
    if not checked:
        return "unchecked"
    if volume_score is None:
        return "unknown"
    if volume_score < 10:
        return "swap" if in_listing else "dead"
    if rank is not None and 1 <= rank <= 3:
        return "own"
    if rank is not None and 4 <= rank <= 10:
        return "push"
    if 10 <= volume_score < 25:
        return "maybe"
    if difficulty_score is not None and difficulty_score <= 55:
        return "target"
    return "hard"


def keyword_field_terms(keywords: str, limit: int = 100) -> str:
    """Trim a comma-separated keywords field to whole terms under ``limit``."""
    kept: List[str] = []
    seen: set[str] = set()
    for raw in (keywords or "").split(","):
        term = re.sub(r"\s+", " ", raw).strip()
        if not term:
            continue
        key = term.lower()
        if key in seen:
            continue
        candidate = ",".join([*kept, term])
        if len(candidate) > limit:
            continue
        seen.add(key)
        kept.append(term)
    return ",".join(kept)



def market_opportunity(
    volume_score: Optional[float],
    difficulty_score: Optional[float],
    density: Optional[float] = None,
    *,
    rank: Optional[int] = None,
) -> Dict[str, Any]:
    """Rank one market's opportunity to build a new product.

    Opportunity = demand met by a gap in the visible long tail, not just
    market size. A market is promising when volume is >= 40 and the top-10
    median rating is no higher than the volume-driven threshold; otherwise a
    smaller but less crowded market can still win if its local density is low.
    """
    # A market needs at least some measured demand before it is even worth
    # considering; below 15 the long tail is too sparse for a new entrant.
    if volume_score is None or volume_score < 15:
        return {
            "opportunity": "dead",
            "score": 0.0,
            "demand_score": None,
            "difficulty_score": None,
            "rank": rank,
            "verdict": "dead",
            "rationale": (
                "Estimated demand is too low to justify a new product; "
                "even a clear competitive gap would not reach enough users."
            ),
        }

    # 40 marks the point where enough people are searching that a well-built
    # product can find its first users. Density below 0.1 means the local
    # market is far less crowded than the US reference point.
    crowding_threshold = 55
    if difficulty_score is not None:
        crowding_threshold = min(crowding_threshold, difficulty_score * 0.6)

    if rank is not None and rank <= 3:
        opportunity = "own"
        score = round(max(0.0, min(100.0, 100 - (difficulty_score or 0) * 0.4)), 1)
    elif rank is not None and rank <= 10:
        opportunity = "push"
        score = round(max(0.0, min(100.0, 75 - (difficulty_score or 10) * 0.35)), 1)
    elif density is not None and density < (0.05 if volume_score >= 40 else 0.1):
        # The local market is quiet but not yet drowned: best niche for a
        # first mover because competitors have not defended the phrase.
        opportunity = "target"
        score = round(max(0.0, min(100.0, 95 - (density * 100) * 0.2 + (volume_score - 15) * 0.3)), 1)
    elif difficulty_score is not None and difficulty_score <= crowding_threshold:
        opportunity = "target"
        score = round(max(0.0, min(100.0, 80 - difficulty_score * 0.35 + (volume_score - 15) * 0.15)), 1)
    else:
        opportunity = "hard"
        score = round(max(0.0, min(100.0, 40 - (difficulty_score or 0) * 0.2 + (volume_score - 15) * 0.05)), 1)

    return {
        "opportunity": opportunity,
        "score": round(min(100.0, max(0.0, score)), 1),
        "demand_score": round(min(100.0, max(0.0, volume_score - 0.25 * (difficulty_score or 0.0))), 1),
        "difficulty_score": difficulty_score,
        "rank": rank,
        "verdict": verdict(
            checked=True,
            volume_score=volume_score,
            difficulty_score=difficulty_score,
            rank=rank,
        ),
        "rationale": (
            f"Demand {volume_score} vs difficulty {difficulty_score or 'n/a'} "
            f"in a market with density {density or 'n/a'} "
            f"(volume >= 40 means a real addressable audience)."
        ),
    }
