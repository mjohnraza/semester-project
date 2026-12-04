"""Draft a customer profile from a chat prompt using live web evidence.

The result is an explicitly-labelled draft: every field is a hypothesis built from
the prompt plus public search snippets, and the snippets travel with the response
so a human can approve or decline the artifact on its evidence. When live search
is disabled or returns nothing, the same heuristics run on the prompt alone and
the response says so instead of pretending the web was used.

Idea-marketplace patterns from bigideasdb.com set the framing (problem first,
customer pain before product) but the site is cited as inspiration, never scraped
or claimed as a source.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List
from urllib.parse import urlparse

from src.agents.web_researcher import WebResearchAgent
from src.config import settings

INSPIRATION_URL = "https://bigideasdb.com/"

_COMMAND_PREFIX = re.compile(
    r"^(?:please\s+)?(?:make|create|draft|build|write|generate|give\s+me)\s+"
    r"(?:me\s+)?(?:a|an|the)?\s*"
    r"(?:new\s+)?(?:customer|client|buyer|user|persona)?\s*"
    r"(?:profile|persona|avatar|icp)?\s*"
    r"(?:for|about|of|on)?\s*",
    re.IGNORECASE,
)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")
_WHITESPACE = re.compile(r"\s+")

_SYMPTOM_HINTS = (
    "manual",
    "spreadsheet",
    "copy",
    "paste",
    "rebuild",
    "chase",
    "scattered",
    "repeat",
    "export",
    "slack",
    "email",
    "dm",
    "workaround",
    "fragmented",
)

# Search results for a niche are mostly marketplace marketing. A sentence only
# becomes a profile field when it describes friction, not a product pitch.
_PAIN_HINTS = (
    "struggle",
    "waste",
    "spend",
    "hours",
    "manual",
    "difficult",
    "hate",
    "frustrat",
    "lose",
    "late",
    "chase",
    "copy",
    "spreadsheet",
    "invoice",
    "admin",
    "rework",
    "repeat",
    "scattered",
    "overwhelm",
    "pain",
    "complain",
    "cost",
    "breaks",
    "slow",
)

_MARKETING_MARKERS = (
    "validated by",
    "backed by",
    "what problems are people",
    "real market demand",
    "ideas",
    "opportunities",
    "sign up",
    "pricing",
    "startups",
    "earn $",
    "revenue",
    "newsletter",
    "analysis of",
    "reveals",
    "review sites",
    "forums",
    "reddit",
    "pain points across",
)


def _clean(text: str) -> str:
    return _WHITESPACE.sub(" ", (text or "").replace("\u2019", "'")).strip()


def _subject(brief: str) -> str:
    """Strip the 'make a customer profile for …' command framing."""
    text = _clean(brief)
    stripped = _COMMAND_PREFIX.sub("", text).strip(" .,:;-")
    return stripped or text


def _segment(subject: str) -> str:
    """A readable segment label from the prompt, kept short."""
    text = _clean(subject).strip(" .,:;-")
    if not text:
        return "your target customer"
    # Keep the persona phrase, drop trailing rationale clauses.
    text = re.split(r"\s+(?:who|that|which|because|so that)\s+", text, maxsplit=1)[0]
    words = text.split()
    label = " ".join(words[:10]).strip(" .,:;-")
    if not label:
        return "your target customer"
    return label[0].upper() + label[1:]


def _contains_hint(lower: str, hints: tuple[str, ...]) -> bool:
    """Whole-word matching so 'template' never matches the hint 'late'."""
    return any(re.search(rf"\b{re.escape(hint)}\b", lower) for hint in hints)


def _is_pain_sentence(sentence: str) -> bool:
    """Keep friction language; reject marketplace pitches and headings."""
    lower = sentence.lower()
    if any(marker in lower for marker in _MARKETING_MARKERS):
        return False
    # Search snippets are full of section headings shaped like questions.
    if re.match(r"^(which|what|how|why|where|who)\b", lower):
        return False
    if sentence.endswith("?") and not _contains_hint(lower, _PAIN_HINTS):
        return False
    return _contains_hint(lower, _PAIN_HINTS)


def _sentences(snippets: List[str], limit: int = 4) -> List[str]:
    """Pull readable, non-duplicated friction sentences from search snippets."""
    found: List[str] = []
    for snippet in snippets:
        for sentence in _SENTENCE_SPLIT.split(_clean(snippet)):
            sentence = sentence.strip(" -–—|")
            if len(sentence) < 40 or len(sentence) > 200:
                continue
            if sentence.lower().startswith(("cookie", "sign in", "log in", "menu")):
                continue
            if not _is_pain_sentence(sentence):
                continue
            if sentence not in found:
                found.append(sentence)
            if len(found) >= limit:
                return found
    return found


def _unique(items: List[str], limit: int = 4) -> List[str]:
    cleaned: List[str] = []
    for item in items:
        text = _clean(item).strip(" .,:;-")
        if text and text not in cleaned:
            cleaned.append(text)
        if len(cleaned) >= limit:
            break
    return cleaned


def _domain(url: str) -> str:
    try:
        return urlparse(url).netloc.replace("www.", "")
    except Exception:  # noqa: BLE001 - a malformed URL must not break the draft
        return "web"


def build_draft(
    brief: str,
    evidence: List[Dict[str, str]],
    web_search_available: bool,
) -> Dict[str, Any]:
    """Build the deterministic draft profile from the prompt and evidence."""
    subject = _subject(brief)
    segment = _segment(subject)
    snippets = [item.get("snippet", "") for item in evidence if item.get("snippet")]
    sentences = _sentences(snippets)
    pain_points = _unique(
        [
            *sentences[:3],
            "The workflow is stitched together from tools that were never designed to talk to each other.",
            "The current process is invisible until something goes wrong, so problems are found late.",
            "The same work is redone by hand because no single source holds the real state.",
        ]
    )
    symptom_evidence = [
        sentence
        for sentence in sentences
        if _contains_hint(sentence.lower(), _SYMPTOM_HINTS) and sentence not in pain_points
    ]
    symptoms = _unique(
        [
            *symptom_evidence[:2],
            "Rebuilds the same report or handoff manually every week.",
            "Keeps working context in spreadsheets, inboxes and chat threads.",
            "Asks the same question twice because the answer is not written down anywhere.",
        ]
    )
    root_cause = (
        "Hypothesis: the root cause is fragmented tooling, not effort. "
        f"{segment} have no single system that owns the work, so every handoff "
        "reintroduces manual steps and hides where time is actually lost."
    )

    grounded = bool(sentences or symptom_evidence)
    if evidence and grounded:
        provenance = (
            f"Draft inferred from your prompt and {len(evidence)} live web result"
            f"{'s' if len(evidence) != 1 else ''}. "
        )
    elif evidence:
        provenance = (
            f"Searched {len(evidence)} live web result"
            f"{'s' if len(evidence) != 1 else ''}, but none described usable customer "
            "friction, so these fields are hypotheses from your prompt. "
        )
    elif web_search_available:
        provenance = "Live web search returned no usable results; this draft is inferred from your prompt alone. "
    else:
        provenance = "Live web search is disabled, so this draft is inferred from your prompt alone. "
    notes = (
        provenance
        + f"Inspired by problem-first idea research at {INSPIRATION_URL}. "
        + "Every field is a hypothesis, not a measured fact — verify it with a real "
        + "customer before you build."
    )

    return {
        "name": f"{segment} — draft persona",
        "segment": segment,
        "contact": None,
        "pain_points": pain_points,
        "symptoms": symptoms,
        "root_cause": root_cause,
        "notes": notes,
        # Internal honesty flag; stripped before the response is returned.
        "grounded": grounded,
    }


async def draft_customer_profile(
    brief: str,
    use_web_search: bool = True,
) -> Dict[str, Any]:
    """Research a customer profile draft and return it with its evidence."""
    brief = _clean(brief)
    subject = _subject(brief)

    evidence: List[Dict[str, str]] = []
    web_search_available = bool(settings.web_search_enabled)
    if use_web_search and web_search_available:
        agent = WebResearchAgent()
        queries = [
            f"site:bigideasdb.com {subject}",
            f"{subject} customer pain points problems",
        ]
        seen: set[str] = set()
        for query in queries:
            try:
                results = await agent.search(query, limit=4)
            except Exception:  # noqa: BLE001 - the draft still works without the web
                results = []
            for result in results:
                url = (result.get("url") or "").strip()
                if not url or url in seen:
                    continue
                seen.add(url)
                evidence.append(
                    {
                        "title": _clean(result.get("title") or _domain(url))[:200],
                        "url": url,
                        "snippet": _clean(result.get("snippet") or "")[:400],
                        "source": _domain(url),
                    }
                )
                if len(evidence) >= 6:
                    break
            if len(evidence) >= 6:
                break

    draft = build_draft(brief, evidence, web_search_available)
    grounded = bool(draft.pop("grounded", False))
    used_web = bool(evidence)
    if used_web and grounded:
        note = (
            f"Researched live across {len(evidence)} public result"
            f"{'s' if len(evidence) != 1 else ''}; nothing is saved until you approve."
        )
    elif used_web:
        note = (
            f"Searched {len(evidence)} public result"
            f"{'s' if len(evidence) != 1 else ''}, but none described usable customer "
            "friction, so the profile fields are hypotheses from your prompt. "
            "Nothing is saved until you approve."
        )
    elif web_search_available and use_web_search:
        note = (
            "Live search returned nothing usable, so the draft was inferred from "
            "your prompt. Nothing is saved until you approve."
        )
    elif not web_search_available:
        note = (
            "Live web search is disabled on this server, so the draft was inferred "
            "from your prompt. Nothing is saved until you approve."
        )
    else:
        note = "Web search was skipped for this draft. Nothing is saved until you approve."

    return {
        "draft": draft,
        "brief": brief,
        "evidence": evidence,
        "web_search_used": used_web,
        "grounded": grounded,
        "web_search_available": web_search_available,
        "inspiration": INSPIRATION_URL,
        "note": note,
    }
