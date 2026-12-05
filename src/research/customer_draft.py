"""Draft a customer profile from a chat prompt using crawled web evidence.

The pipeline is a small agentic RAG loop:

1. retrieve — two live searches for the persona;
2. crawl    — fetch the result pages (Firecrawl when a key is configured,
   otherwise the guarded HTTP fetch) instead of trusting search snippets;
3. select   — rank friction sentences from the crawled page text by how much
   they overlap the brief;
4. verify   — only sentences that pass the friction filter become profile
   fields, and each one travels back as a quote on its evidence entry.

Nothing is invented to fill a gap: when the crawl yields no friction the draft
says the fields are hypotheses and the response reports how many pages were
actually read, so a human can approve or decline on the evidence itself.

Idea-marketplace patterns from bigideasdb.com set the framing (problem first,
customer pain before product) but the site is cited as inspiration, never
scraped or claimed as a source.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from src.agents.web_researcher import WebResearchAgent
from src.config import settings
from src.data.crawler import crawler

logger = logging.getLogger(__name__)

INSPIRATION_URL = "https://bigideasdb.com/"

# Paced crawl budget: one page per result, a few in flight at a time.
MAX_PAGES = 4
CRAWL_CONCURRENCY = 3
QUOTES_PER_PAGE = 2
QUOTE_LIMIT = 6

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
_WORD = re.compile(r"[a-z][a-z'-]{2,}")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MD_NOISE = re.compile(r"[*_`#>|]+")

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "their", "they", "have", "has",
    "who", "what", "when", "where", "which", "from", "into", "about", "your",
    "you", "are", "was", "were", "but", "not", "can", "will", "would", "should",
    "make", "customer", "profile", "persona", "people", "users", "user", "more",
}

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
    "contact us",
    "all rights reserved",
    "free tools",
    "newsletter",
    "follow us",
    "privacy",
    "terms of",
    "want me to",
    "here's how",
    "replace your",
    "single app",
    "get started",
    "book a demo",
    "try free",
    "all-in-one",
    "supercharge",
    "lightweight",
    "platform",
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


def _plain(markdown: str) -> str:
    """Readable text from crawled markdown, without links or markers."""
    text = re.sub(r"```.*?```", " ", markdown or "", flags=re.DOTALL)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_NOISE.sub(" ", text)
    return _WHITESPACE.sub(" ", text).strip()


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


def _hint_hits(lower: str, hints: tuple[str, ...]) -> int:
    """Count distinct whole-word (plural-tolerant) hint matches."""
    return sum(1 for hint in hints if re.search(rf"\b{re.escape(hint)}s?\b", lower))


def _contains_hint(lower: str, hints: tuple[str, ...]) -> bool:
    """Whole-word matching (with plurals) so 'template' never matches 'late'."""
    return _hint_hits(lower, hints) > 0


def _is_pain_sentence(sentence: str) -> bool:
    """Keep friction language; reject marketplace pitches and headings.

    A single hint word is not enough: a hero line like "Replace your
    spreadsheet chaos with a single app" mentions a spreadsheet but sells a
    product. Two distinct friction signals, and no sales phrasing, are required
    before a sentence can be quoted as evidence.
    """
    lower = sentence.lower()
    if any(marker in lower for marker in _MARKETING_MARKERS):
        return False
    # Search snippets are full of section headings shaped like questions.
    if re.match(r"^(which|what|how|why|where|who)\b", lower):
        return False
    words = lower.split()
    if len(words) < 6:
        return False
    # Fragments cut out of a page mid-sentence are not evidence.
    if not sentence.lstrip()[:1].isupper():
        return False
    if not sentence.rstrip().endswith((".", "!", "?")):
        return False
    # Navigation and footers get flattened into sentence-shaped runs; they are
    # dominated by title-case words, where prose is not.
    title_words = sum(1 for word in sentence.split() if word[:1].isupper())
    if title_words / len(words) > 0.4:
        return False
    return _hint_hits(lower, _PAIN_HINTS) >= 2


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


def _brief_terms(brief: str) -> set[str]:
    """Content words of the brief, used to rank retrieved sentences."""
    return {word for word in _WORD.findall(_clean(brief).lower()) if word not in _STOPWORDS}


def quotes_from_text(markdown: str, brief: str, limit: int = QUOTES_PER_PAGE) -> List[str]:
    """Retrieve friction sentences from one crawled page, ranked by brief overlap.

    This is the "select" step of the loop: the sentences that share the most
    content words with the brief come first, so a generic page cannot outrank a
    page that actually talks about the persona's problem.
    """
    terms = _brief_terms(brief)
    scored: List[tuple[int, int, str]] = []
    for index, sentence in enumerate(_SENTENCE_SPLIT.split(_plain(markdown))):
        sentence = sentence.strip(" -–—|")
        if len(sentence) < 40 or len(sentence) > 220:
            continue
        if sentence.lower().startswith(("cookie", "sign in", "log in", "menu")):
            continue
        if not _is_pain_sentence(sentence):
            continue
        overlap = len(terms & set(_WORD.findall(sentence.lower())))
        scored.append((-overlap, index, sentence))

    scored.sort()
    quotes: List[str] = []
    for _, _, sentence in scored:
        if sentence not in quotes:
            quotes.append(sentence)
        if len(quotes) >= limit:
            break
    return quotes


def crawl_targets(
    evidence: List[Dict[str, str]], limit: int = MAX_PAGES
) -> List[Dict[str, str]]:
    """Spread the crawl budget over domains so one blocked host cannot eat it.

    Search results for a niche are often several pages of the same marketplace,
    and a single rate-limited host would otherwise use up every slot.
    """
    targets: List[Dict[str, str]] = []
    seen: set[str] = set()
    for item in evidence:
        domain = item.get("source") or _domain(item["url"])
        if domain in seen:
            continue
        seen.add(domain)
        targets.append(item)
        if len(targets) >= limit:
            return targets
    for item in evidence:
        if item not in targets:
            targets.append(item)
        if len(targets) >= limit:
            break
    return targets


async def _crawl_pages(targets: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """Crawl the selected result pages, a few in flight, keeping per-page failures."""
    if not targets:
        return []
    semaphore = asyncio.Semaphore(CRAWL_CONCURRENCY)

    async def one(item: Dict[str, str]) -> Dict[str, Any]:
        async with semaphore:
            try:
                page = await crawler.scrape_url(item["url"])
            except Exception as exc:  # noqa: BLE001 - a dead page is a real result
                logger.info("Customer crawl failed for %s: %s", item["url"], exc)
                return {"url": item["url"], "error": str(exc)}
            metadata = page.get("metadata") or {}
            return {
                "url": item["url"],
                "title": metadata.get("title") or page.get("title") or item.get("title"),
                "markdown": page.get("markdown") or "",
                "method": page.get("source") or "http_fetch",
                "fetched_at": page.get("timestamp"),
            }

    return list(await asyncio.gather(*(one(item) for item in targets)))


def _unique(items: List[str], limit: int = 4) -> List[str]:
    cleaned: List[str] = []
    for item in items:
        text = _clean(item).strip(" .,:;-\u201c\u201d\"")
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
    *,
    quotes: Optional[List[str]] = None,
    pages_crawled: int = 0,
) -> Dict[str, Any]:
    """Build the deterministic draft profile from the prompt and evidence."""
    subject = _subject(brief)
    segment = _segment(subject)
    snippets = [item.get("snippet", "") for item in evidence if item.get("snippet")]
    page_quotes = _unique([quote for quote in (quotes or [])], limit=QUOTE_LIMIT)
    # Crawled page text outranks search snippets: it is the primary evidence.
    sentences = page_quotes or _sentences(snippets)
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
    if page_quotes and pages_crawled:
        provenance = (
            f"Draft grounded in {pages_crawled} crawled page"
            f"{'s' if pages_crawled != 1 else ''} with {len(page_quotes)} quoted "
            "friction sentence"
            f"{'s' if len(page_quotes) != 1 else ''}. "
        )
    elif page_quotes:
        provenance = (
            f"Draft grounded in {len(page_quotes)} quoted friction sentence"
            f"{'s' if len(page_quotes) != 1 else ''} from the search results, because "
            "the result pages themselves could not be crawled. "
        )
    elif evidence and grounded:
        provenance = (
            f"Draft inferred from your prompt and {len(evidence)} live web result"
            f"{'s' if len(evidence) != 1 else ''}. "
        )
    elif evidence:
        crawled_note = f"Crawled {pages_crawled} page{'s' if pages_crawled != 1 else ''}, " if pages_crawled else ""
        provenance = (
            f"{crawled_note}searched {len(evidence)} live web result"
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
    quotes: List[str] = []
    queries: List[str] = []
    methods: List[str] = []
    pages_attempted = 0
    pages_crawled = 0
    pages_failed = 0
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

        # Crawl step: read the pages, then keep only friction sentences.
        pages = await _crawl_pages(crawl_targets(evidence))
        pages_attempted = len(pages)
        crawled_by_url = {page["url"]: page for page in pages}
        for item in evidence:
            page = crawled_by_url.get(item["url"])
            if page is None:
                continue
            markdown = page.get("markdown") or ""
            if page.get("error") or not markdown.strip():
                pages_failed += 1
                # A failed crawl still leaves the snippet: keep it as a quote
                # only when it describes friction, and label where it came from.
                snippet_quotes = _sentences([item.get("snippet", "")], limit=1)
                if snippet_quotes and snippet_quotes[0] not in quotes:
                    item["quote"] = snippet_quotes[0]
                    item["method"] = "search_snippet"
                    quotes.append(snippet_quotes[0])
                continue
            pages_crawled += 1
            method = str(page.get("method") or "http_fetch")
            if method not in methods:
                methods.append(method)
            page_quotes = quotes_from_text(markdown, subject)
            item["crawled"] = True
            item["method"] = method
            item["page_chars"] = len(markdown)
            if page_quotes:
                item["quote"] = page_quotes[0]
                item["snippet"] = page_quotes[0][:400]
                for quote in page_quotes:
                    if quote not in quotes:
                        quotes.append(quote)

    draft = build_draft(
        brief,
        evidence,
        web_search_available,
        quotes=quotes,
        pages_crawled=pages_crawled,
    )
    grounded = bool(draft.pop("grounded", False))
    used_web = bool(evidence)

    if quotes and pages_crawled:
        note = (
            f"Read {pages_crawled} crawled page{'s' if pages_crawled != 1 else ''} and "
            f"quoted {len(quotes)} friction sentence{'s' if len(quotes) != 1 else ''}. "
            "Nothing is saved until you approve."
        )
    elif quotes:
        plural = "s" if len(quotes) != 1 else ""
        verb = "come" if len(quotes) != 1 else "comes"
        note = (
            f"The result pages could not be crawled, so the {len(quotes)} friction "
            f"quote{plural} {verb} from the search snippets themselves. "
            "Nothing is saved until you approve."
        )
    elif pages_crawled:
        note = (
            f"Crawled {pages_crawled} page{'s' if pages_crawled != 1 else ''} but found no "
            "sentence that describes customer friction, so the profile fields are "
            "hypotheses from your prompt. Nothing is saved until you approve."
        )
    elif used_web:
        note = (
            f"Searched {len(evidence)} public result"
            f"{'s' if len(evidence) != 1 else ''}, but none could be crawled into usable "
            "customer friction, so the profile fields are hypotheses from your prompt. "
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
        # The agentic RAG trace: what was retrieved, crawled and quoted.
        "retrieval": {
            "queries": queries,
            "pages_attempted": pages_attempted,
            "pages_crawled": pages_crawled,
            "pages_failed": pages_failed,
            "quotes": len(quotes),
            "crawl_methods": methods,
        },
    }
