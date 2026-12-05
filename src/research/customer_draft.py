"""Draft a customer profile from a chat prompt with an agentic RAG loop.

The loop has four stages and can repeat the retrieval stage once:

1. **plan** — derive two rounds of queries from the brief: a general pain query,
   a complaint query, and first-person phrasings for the complaint channels.
2. **retrieve** — run those queries in parallel against two kinds of source:
   web search (Firecrawl when a key is configured, otherwise DuckDuckGo) whose
   pages are then crawled, and the keyless first-person channels in
   :mod:`src.research.complaint_sources` (Hacker News, Stack Exchange) whose
   text is already the page's own words.
3. **index + retrieve again** — every friction sentence from every source is
   embedded with the project's embedder (sentence-transformers, else TF-IDF)
   and queried through Qdrant against the brief. If the scan still has fewer
   than :data:`MIN_FIRST_PERSON` first-person passages, the agent reformulates
   and runs one more round instead of returning blog advice.
4. **verify** — only sentences that pass the friction filter become profile
   fields, first-person friction is ranked first, each one travels back as a
   quote on its evidence entry, and the trace records every round.

Nothing is invented to fill a gap: when the scan yields no friction the draft
says the fields are hypotheses and the response reports how many pages were
actually read, so a human can approve or decline on the evidence itself.

Idea-marketplace patterns from bigideasdb.com set the framing (problem first,
customer pain before product) but the site is cited as inspiration, never
scraped or claimed as a source.
"""
from __future__ import annotations

import asyncio
import html
import logging
import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from src.agents.customer_research_agent import CustomerResearchAgent
from src.agents.draft_writer_agent import DraftWriterAgent

# Backwards-compatible alias: existing tests and callers patch
# ``customer_draft.WebResearchAgent``; the customer research specialist now
# owns that role.
WebResearchAgent = CustomerResearchAgent
from src.config import settings
from src.data.crawler import crawler
from src.research.complaint_sources import search_complaints
from src.research.evidence_index import rank_passages

logger = logging.getLogger(__name__)

INSPIRATION_URL = "https://bigideasdb.com/"

# Paced crawl budget: results are spread over domains, a few pages in flight at
# a time, and enough pages read that a scan is not decided by one lucky page.
MAX_PAGES = 8
MAX_RESULTS = 10
CRAWL_CONCURRENCY = 3
QUOTES_PER_PAGE = 4
QUOTES_PER_SOURCE = 3
QUOTE_LIMIT = 12
# The loop asks for more evidence while first-person passages are this scarce.
MIN_FIRST_PERSON = 2
MAX_ROUNDS = 2
COMPLAINTS_PER_QUERY = 4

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

# A first-person sentence is the persona speaking, not a writer advising them:
# "I spend every Friday chasing invoices" outranks "a friendly nudge resolves
# most late payments at this stage". A bare "I" is not enough — blog authors
# write "in this guide, I am walking you through…" — so the pronoun has to act
# on friction or own the work that hurts.
_FIRST_PERSON_ACTION = re.compile(
    r"\b(?:i|we)\s+(?:spend|spent|waste|wasted|hate|dread|forget|forgot|chase|chased|"
    r"lose|lost|rebuild|rebuilt|copy|copied|redo|resent|struggle|sat|sit|end\s+up|"
    r"get\s+stuck|never\s+know|keep\s+having|have\s+to|need\s+to|can't\s+keep|"
    r"don't\s+have|still\s+have)\b",
    re.IGNORECASE,
)
_FIRST_PERSON_POSSESSIVE = re.compile(
    r"\b(?:my|our)\s+(?:invoices?|clients?|payments?|bills?|spreadsheets?|emails?|"
    r"reminders?|books|admin|paperwork|time|money|backlog|queue)\b",
    re.IGNORECASE,
)
_SECOND_PERSON_ACTION = re.compile(
    r"\byou(?:'re|\s+are)?\s+(?:spend|waste|hate|dread|forget|chase|lose|rebuild|copy|"
    r"redo|struggle|end\s+up|get\s+stuck|never\s+know|have\s+to|need\s+to)\b|"
    r"\byour\s+(?:invoices?|clients?|payments?|bills?|spreadsheets?|emails?|reminders?|"
    r"books|admin|paperwork|money)\b",
    re.IGNORECASE,
)
_FIRST_PERSON_BONUS = 10
# Second person still speaks about the customer ("you spend hours rebuilding…"),
# so it outranks third-person prose but never the persona's own "I/we".
_SECOND_PERSON_BONUS = 5
_SIMILARITY_WEIGHT = 6

# The filter is four general rules, read off the grammar of a sentence rather
# than a growing list of phrases lifted from the last page we happened to crawl.
#
# Rule 1  shape — prose with a subject and a verb, not code, a template, a
#         fragment, a navigation run or a heading (see _broken_quote,
#         _looks_like_code, _PLACEHOLDER and the shape checks below).
# Rule 2  voice — a directive is the writer telling the reader what to do:
#         "Treat it like any other invoice", "Be sure to include a late fee",
#         "You still need to communicate the deadline". Grammar finds them: a
#         base-form verb in first position, a lead-in that announces a how-to,
#         or an obligation aimed at "you".
# Rule 3  intent — a pitch describes what a product does for you ("so you can",
#         "helps you", "will remind you", "all-in-one"), which is the vendor's
#         claim, not the customer's friction.
# Rule 4  content — the sentence has to describe friction, not just name the
#         topic: two friction words, or one when the persona is speaking.
_IMPERATIVE_VERBS = (
    "add", "agree", "ask", "avoid", "be", "book", "charge", "check", "choose",
    "confirm", "consider", "contact", "document", "escalate", "follow", "include",
    "invoice", "keep", "learn", "make", "never", "always", "pick", "present",
    "put", "remember", "review", "send", "set", "skip", "start", "state", "stop",
    "treat", "try", "use", "wait", "write",
)
_DIRECTIVE = re.compile(
    r"^(?:e\.g\.,?|i\.e\.,?|(?:"
    + "|".join(_IMPERATIVE_VERBS)
    + r")\b|"
    r"(?:(?:here|that|this)['\u2019]?s (?:how|what|why)|learn how|how to|read more)\b|"
    r"\byou\s+(?:should|must|need\s+to|have\s+to|ought\s+to|can|may\s+want\s+to|"
    r"['\u2019]ll\s+want\s+to)\b|"
    r"\b(?:we|i)\s+recommend\b|\bmake\s+sure\b|\bbe\s+sure\b|"
    r"\b(?:pro|quick)\s+tip\b|\b(?:don|doesn|didn)['\u2019]?t\s+forget\b|"
    # The writer talking about the piece, and sample letters inside it, are
    # both the author's voice rather than the customer's.
    r"\b(?:in|for)\s+this\s+(?:guide|article|post|section)\b|"
    r"\bbefore\s+we\b|\bwe(?:['\u2019]ll|\s+will)?\s+(?:cover|delve|walk|look\s+at|address)\b|"
    r"\b(?:below|next),?\s+(?:we|you)\b|^(?:hi|hello|hey|dear)\b|"
    r"\bwant\s+me\s+to\b|\bshould\s+i\b|"
    r"^(?:a|an|the)\s+\w+\s+that\b)",
    re.IGNORECASE,
)
# Hero copy and navigation get flattened into one run: "Lightweight Invoicing
# for freelancers Platform Replace your chaos with a single app". Any clause
# that opens with an imperative verb is still an instruction.
_CLAUSE_SPLIT = re.compile(r"[.:;?!]\s+|[\u2014\u2013]")
_IMPERATIVE_START = re.compile(
    r"^(?:" + "|".join(_IMPERATIVE_VERBS) + r")\b", re.IGNORECASE
)
# "Listabot is an iOS app I've been making" announces a product.
_PRODUCT_ANNOUNCEMENT = re.compile(
    r"\b(?:is|are|was)\s+(?:an?|the|my|our|your)\s+[\w-]+\s+"
    r"(?:app|tool|service|platform|saas|product|startup)\b|"
    r"\b(?:i|we)['\u2019]?ve\s+been\s+(?:making|building)\b",
    re.IGNORECASE,
)
_PROMISE = re.compile(
    r"\b(?:helps?|lets?|allows?|enables?|saves?|gives?)\s+(?:you|your)\b|"
    r"\bso\s+you\s+can\b|\bdesigned\s+(?:to|for)\b|"
    r"\bwill\s+(?:help|save|let|remind|keep|turn|make)\b|"
    r"\ball[- ]in[- ]one\b|\breplace\s+your\b|\ba\s+single\s+(?:app|tool|platform)\b|"
    r"\bget\s+started\b|\bsign\s+up\b|\bbook\s+a\s+demo\b|"
    r"\bfree\s+(?:tool|trial|account)\b|\bcontact\s+us\b|\ball\s+rights\s+reserved\b|"
    r"\b(?:follow\s+us|join\s+(?:us|our)|newsletter|pricing|privacy|terms\s+of)\b|"
    r"\b(?:platform|solution|app|tool|software)\s+(?:that|for|to)\b"
)
# Long sentences carry the most friction (scope creep, dread before a call),
# so the window has to be wide enough to keep them whole.
_MAX_SENTENCE_CHARS = 300

# "Hi [Client Name], Invoice [NUMBER] was due on [DUE DATE]" is an email
# template, not a description of anyone's pain.
_PLACEHOLDER = re.compile(r"\[[A-Za-z][A-Za-z ]{1,}\]")


def _broken_quote(sentence: str) -> bool:
    """Unpaired or dangling quotation marks mean the text was cut mid-template."""
    if sentence.count('"') % 2:
        return True
    # A quote that lost its opening mark: "Want me to send a change order?' This…"
    if re.search(r"[?!.,]'\s", sentence):
        return True
    stripped = sentence.strip()
    return stripped[:1] in {'"', "\u201c", "'"} or stripped[-1:] in {'"', "\u201d"}

_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "their", "they", "have", "has",
    "who", "what", "when", "where", "which", "from", "into", "about", "your",
    "you", "are", "was", "were", "but", "not", "can", "will", "would", "should",
    "make", "customer", "profile", "persona", "people", "users", "user", "more",
}

# Words that only restate the request ("freelance designers") or the feeling
# ("hate"), not the problem itself: a complaint channel searches better for
# "invoicing" than for "hate invoicing".
_PERSONA_GENERIC = {"freelance", "freelancer", "freelancers", "designer", "designers"}
_SENTIMENT_WORDS = {
    "hate",
    "hates",
    "love",
    "loves",
    "struggle",
    "struggles",
    "frustrated",
    "annoyed",
    "tired",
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

# Rule 4's vocabulary: states and consequences of friction, not the topic
# itself. "Invoice" is a topic word the brief already supplies; "unpaid" and
# "chasing" are the friction.
_FRICTION_WORDS = (
    "struggle",
    "waste",
    "spend",
    "hours",
    "manual",
    "difficult",
    "hate",
    "frustrat",
    "overwhelm",
    "exhaust",
    "drain",
    "nightmare",
    "headache",
    "resent",
    "guilt",
    "pain",
    "complain",
    "rework",
    "repeat",
    "chase",
    "tedious",
    "annoying",
    "burden",
    "stress",
    "mess",
    "chaos",
    "awkward",
    "scattered",
    "behind",
    "slow",
    "late",
    "lost",
    "unpaid",
    "overdue",
    "forgot",
    "forget",
    "mistake",
    "error",
    "break",
    "cost",
)

# A short comment is a whole turn of speech, not a page: it earns a lower
# shape bar so "I hate invoicing, it eats my Fridays." can still be quoted.
_COMMENT_MIN_CHARS = 25
_COMMENT_MIN_WORDS = 5

# Per-channel accounting, so a scan can say which source earned a quote. Web
# pages are grouped as one channel rather than per domain: the decision this
# supports is "did this channel pay off", and a scan reads a dozen blogs.
_CHANNEL_OF_METHOD = {
    "hn_comment": "hacker_news",
    "stackexchange_question": "stack_exchange",
    "github_issue": "github",
}
_CHANNEL_COUNTERS = ("posts_read", "posts_quoted", "quotes_kept", "quotes_in_draft")
_CHANNEL_ROUND_COUNTERS = ("posts_read", "posts_quoted", "quotes_kept")


def _channel_of(method: str) -> str:
    """Which channel a source belongs to: one of the complaint feeds or web."""
    return _CHANNEL_OF_METHOD.get((method or "").strip(), "web")


def _new_channel_stats() -> Dict[str, Dict[str, int]]:
    return {
        name: {counter: 0 for counter in _CHANNEL_COUNTERS}
        for name in ("web", "hacker_news", "stack_exchange")
    }


def _bump_channel(
    stats: Dict[str, Dict[str, int]], channel: str, counter: str, amount: int = 1
) -> None:
    bucket = stats.setdefault(channel, {name: 0 for name in _CHANNEL_COUNTERS})
    bucket[counter] = bucket.get(counter, 0) + amount


def _snapshot_channels(stats: Dict[str, Dict[str, int]]) -> Dict[str, Dict[str, int]]:
    return {name: dict(values) for name, values in stats.items()}


def _channel_delta(
    stats: Dict[str, Dict[str, int]], before: Dict[str, Dict[str, int]]
) -> Dict[str, Dict[str, int]]:
    """What one round contributed, so a second round cannot hide a dead channel."""
    delta: Dict[str, Dict[str, int]] = {}
    for name, values in stats.items():
        change = {
            counter: values.get(counter, 0) - before.get(name, {}).get(counter, 0)
            for counter in _CHANNEL_ROUND_COUNTERS
        }
        if any(change.values()):
            delta[name] = change
    return delta


def _clean(text: str) -> str:
    return _WHITESPACE.sub(" ", (text or "").replace("\u2019", "'")).strip()


def _plain(markdown: str) -> str:
    """Readable text from crawled markdown, without links or markers."""
    # The guarded HTTP fetcher returns some sites as raw HTML; scripts and tags
    # would otherwise be quoted as if they were sentences.
    text = re.sub(
        r"<(script|style|noscript|template)\b.*?</\1>",
        " ",
        markdown or "",
        flags=re.DOTALL | re.IGNORECASE,
    )
    text = re.sub(r"<[^>]{0,400}>", " ", text)
    text = re.sub(r"```.*?```", " ", text, flags=re.DOTALL)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_NOISE.sub(" ", text)
    # The fetcher leaves some entities half-escaped ("& x27;Sure"), which read
    # badly inside a quote.
    text = html.unescape(text).replace("& x27;", "'")
    return _WHITESPACE.sub(" ", text).strip()


# Crawled pages carry inline scripts, JSON-LD and minified blobs that split into
# sentence-shaped runs; they must never be quoted as a customer's words.
_CODE_MARKERS = (
    "@context",
    "schema.org",
    "function(",
    "=>",
    "document.",
    "queryselector",
    "performance.now",
    "addeventlistener",
    "window.",
    "catch{",
    "}};",
    '\\"',
)


def _looks_like_code(sentence: str) -> bool:
    lower = sentence.lower()
    if any(marker in lower for marker in _CODE_MARKERS):
        return True
    if "{" in sentence or "}" in sentence:
        return True
    # A long unbroken run is a URL, a hash or minified code, not prose.
    return bool(re.search(r"\S{60,}", sentence))


def _dedupe_key(sentence: str) -> str:
    """Two sentences that differ only by a leading conjunction are one quote."""
    key = re.sub(r"[^a-z0-9 ]+", "", sentence.lower()).strip()
    key = re.sub(r"^(while|but|and|if|then|so|yet|though)\s+", "", key)
    return key[:90]


# Crawled pages repeat the same claim with a reworded lead-in. Two quotes that
# share most of their words are the same evidence, and should be shown once.
_NEAR_DUPLICATE_RATIO = 0.7


def _words_of(sentence: str) -> set[str]:
    return {word for word in _WORD.findall(sentence.lower()) if word not in _STOPWORDS}


def _is_near_duplicate(sentence: str, kept: List[str]) -> bool:
    words = _words_of(sentence)
    if not words:
        return False
    for other in kept:
        shared = words & _words_of(other)
        union = words | _words_of(other)
        if union and len(shared) / len(union) >= _NEAR_DUPLICATE_RATIO:
            return True
    return False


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


def _persona_terms(subject: str) -> List[str]:
    """Who the customer is, from the segment: "Freelance designers" -> both.

    These are the anchors a source has to mention before its sentences may be
    quoted. A workplace question about itemising an employer's invoices is
    real friction, for a different customer, so it must not become evidence.
    """
    segment = _segment(subject)
    anchors: List[str] = []
    for word in _WORD.findall(segment.lower()):
        if word in _STOPWORDS or word in _SENTIMENT_WORDS:
            continue
        if word not in anchors:
            anchors.append(word)
    return anchors


def _persona_match(text: str, anchors: List[str]) -> bool:
    """True when the text mentions the persona (prefix match handles plurals)."""
    if not anchors:
        return True
    words = {word.lower() for word in _WORD.findall((text or "").lower())}
    return any(
        any(word.startswith(anchor[:6]) for word in words) for anchor in anchors
    )


def _problem_match(text: str, keywords: List[str]) -> bool:
    """True when the text is about the persona's problem, not just the persona.

    A Hacker News comment about how much tax a freelancer owes mentions the
    persona, so the persona gate alone would let it through.
    """
    if not keywords:
        return True
    words = {word.lower() for word in _WORD.findall((text or "").lower())}
    return any(
        any(word.startswith(keyword[:6]) for word in words) for keyword in keywords
    )


def _hint_hits(lower: str, hints: tuple[str, ...]) -> int:
    """Count distinct whole-word (plural-tolerant) hint matches."""
    return sum(1 for hint in hints if re.search(rf"\b{re.escape(hint)}s?\b", lower))


def _contains_hint(lower: str, hints: tuple[str, ...]) -> bool:
    """Whole-word matching (with plurals) so 'template' never matches 'late'."""
    return _hint_hits(lower, hints) > 0


def _is_first_person(sentence: str) -> bool:
    """True when the sentence reads as the customer, not as a writer advising.

    The speaking "I" has to open the sentence (or own a problem noun): a "we"
    eight words in is the author announcing what the article will cover.
    """
    if _FIRST_PERSON_POSSESSIVE.search(sentence):
        return True
    action = _FIRST_PERSON_ACTION.search(sentence)
    return bool(action and action.start() < 40)


def _is_second_person(sentence: str) -> bool:
    """True when the sentence addresses the customer's own experience."""
    return bool(_SECOND_PERSON_ACTION.search(sentence))


def _is_directive(sentence: str) -> bool:
    """Rule 2: the writer is telling the reader what to do."""
    if _DIRECTIVE.search(sentence.strip()):
        return True
    return any(
        _IMPERATIVE_START.match(clause.strip())
        for clause in _CLAUSE_SPLIT.split(sentence)
        if clause.strip()
    )


# A benefit verb with an abstract subject is a claim about the world
# ("a friendly nudge resolves most late payments"), not someone's experience.
_BENEFIT_VERB = re.compile(
    r"\b(?:resolves?|prevents?|avoids?|ensures?|reduces?|improves?|eliminates?|"
    r"guarantees?|maximi[sz]es?|unlocks?|streamlines?)\b",
    re.IGNORECASE,
)


def _is_pitch(sentence: str) -> bool:
    """Rule 3: the sentence sells what a product or a tactic will do."""
    if _PRODUCT_ANNOUNCEMENT.search(sentence):
        return True
    if _is_first_person(sentence):
        return bool(_PROMISE.search(sentence))
    return bool(_PROMISE.search(sentence) or _BENEFIT_VERB.search(sentence))


def _friction_hits(sentence: str) -> int:
    """Rule 4: how many distinct friction words the sentence carries."""
    return _hint_hits(sentence.lower(), _FRICTION_WORDS)


def _is_pain_sentence(
    sentence: str,
    *,
    min_words: int = 6,
    require_ending: bool = True,
    problem_terms: Optional[List[str]] = None,
) -> bool:
    """Apply the four filter rules to one sentence.

    A page sentence has to be a whole sentence and carry two friction words; a
    first-person sentence from a comment only needs one, because the persona
    saying "I" about the brief's own problem is the strongest evidence there
    is.
    """
    lower = sentence.lower()
    # Rule 1 — shape.
    if _looks_like_code(sentence) or _PLACEHOLDER.search(sentence):
        return False
    if _broken_quote(sentence):
        return False
    if re.match(r"^(which|what|how|why|where|who)\b", lower):
        return False
    words = lower.split()
    if len(words) < min_words:
        return False
    if not sentence.lstrip()[:1].isupper():
        return False
    if require_ending and not sentence.rstrip().endswith((".", "!", "?")):
        return False
    title_words = sum(1 for word in sentence.split() if word[:1].isupper())
    if title_words / len(words) > 0.4:
        return False
    # Rules 2 and 3 — voice and intent.
    if _is_directive(sentence) or _is_pitch(sentence):
        return False
    # Rule 4 — content, as two signals. Friction vocabulary is one signal; the
    # brief's problem word or the persona speaking in the first person is the
    # other. A sentence needs two, so "the invoice sat unpaid for 30, 60, 90
    # days" qualifies while "invoicing is important" does not.
    hits = _friction_hits(sentence)
    speaks = _is_first_person(sentence)
    on_problem = bool(problem_terms) and _problem_match(sentence, problem_terms)
    if hits >= 2:
        return True
    if hits == 0:
        return speaks and on_problem
    return speaks or on_problem


def _brief_terms(brief: str) -> set[str]:
    """Content words of the brief, used to rank retrieved sentences."""
    return {word for word in _WORD.findall(_clean(brief).lower()) if word not in _STOPWORDS}


def _keywords(subject: str) -> List[str]:
    """Problem words from the brief, ordered, for complaint-channel queries."""
    words = [
        word
        for word in _WORD.findall(_clean(subject).lower())
        if word not in _STOPWORDS
        and word not in _PERSONA_GENERIC
        and word not in _SENTIMENT_WORDS
    ]
    ordered: List[str] = []
    for word in words:
        if word not in ordered:
            ordered.append(word)
    return ordered


def _quote_score(sentence: str, terms: set[str]) -> int:
    """Friction sentences that speak in the first person come first."""
    lower = sentence.lower()
    first_person = _FIRST_PERSON_BONUS if _is_first_person(sentence) else 0
    if not first_person and _is_second_person(sentence):
        first_person = _SECOND_PERSON_BONUS
    overlap = min(4, len(terms & set(_WORD.findall(lower))))
    friction = min(5, _friction_hits(sentence))
    return first_person + overlap + friction * 2


def quote_candidates(
    markdown: str,
    brief: str,
    limit: int = QUOTES_PER_PAGE,
    *,
    min_chars: int = 40,
    min_words: int = 6,
    require_ending: bool = True,
    problem_terms: Optional[List[str]] = None,
) -> List[str]:
    """Friction sentences from one page, best first.

    This is the per-page half of the "select" step: first-person friction is
    promoted, brief overlap breaks the tie, and the page yields several quotes
    instead of the single one that used to stand in for the whole scan. The
    shape thresholds are arguments because a comment is a turn of speech and a
    page is prose: see :func:`_passages_from_text`.
    """
    terms = _brief_terms(brief)
    # The brief's problem words let the persona's own "I" count as evidence
    # ("Invoicing eats my weekends: I rebuild the same invoice every month").
    problems = problem_terms if problem_terms is not None else _keywords(brief)
    scored: List[tuple[int, int, str]] = []
    for index, sentence in enumerate(_SENTENCE_SPLIT.split(_plain(markdown))):
        sentence = _WHITESPACE.sub(" ", sentence.strip(" -–—|")).strip()
        if len(sentence) < min_chars or len(sentence) > _MAX_SENTENCE_CHARS:
            continue
        if sentence.lower().startswith(("cookie", "sign in", "log in", "menu")):
            continue
        if not _is_pain_sentence(
            sentence,
            min_words=min_words,
            require_ending=require_ending,
            problem_terms=problems,
        ):
            continue
        scored.append((-_quote_score(sentence, terms), index, sentence))

    scored.sort()
    quotes: List[str] = []
    seen: set[str] = set()
    for _, _, sentence in scored:
        key = _dedupe_key(sentence)
        if key in seen or _is_near_duplicate(sentence, quotes):
            continue
        seen.add(key)
        quotes.append(sentence)
        if len(quotes) >= limit:
            break
    return quotes


def quotes_from_text(markdown: str, brief: str, limit: int = QUOTES_PER_PAGE) -> List[str]:
    """Backwards-compatible alias for :func:`quote_candidates`."""
    return quote_candidates(markdown, brief, limit=limit)


def rank_quotes(
    candidates: List[Dict[str, str]],
    brief: str,
    similarities: Optional[Dict[str, float]] = None,
    limit: int = QUOTE_LIMIT,
) -> List[Dict[str, str]]:
    """Order the whole scan's candidates: first person, then brief similarity.

    ``similarities`` comes from Qdrant; an empty mapping just means the lexical
    score decides, so a missing vector store never empties the evidence.
    """
    terms = _brief_terms(brief)
    scored: List[tuple[int, int, Dict[str, str]]] = []
    for index, candidate in enumerate(candidates):
        similarity = float((similarities or {}).get(candidate["text"], 0.0))
        score = _quote_score(candidate["text"], terms) + round(similarity * _SIMILARITY_WEIGHT)
        scored.append((-score, index, candidate))
    scored.sort()

    ranked: List[Dict[str, str]] = []
    seen: set[str] = set()
    kept_texts: List[str] = []
    for _, _, candidate in scored:
        key = _dedupe_key(candidate["text"])
        if key in seen or _is_near_duplicate(candidate["text"], kept_texts):
            continue
        seen.add(key)
        kept_texts.append(candidate["text"])
        ranked.append(candidate)
        if len(ranked) >= limit:
            break
    return ranked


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
    first_person_quotes: int = 0,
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
        speaker = f", {first_person_quotes} in their own words" if first_person_quotes else ""
        provenance = (
            f"Draft grounded in {pages_crawled} read page"
            f"{'s' if pages_crawled != 1 else ''} with {len(page_quotes)} quoted "
            "friction sentence"
            f"{'s' if len(page_quotes) != 1 else ''}{speaker}. "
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


def _sentences(snippets: List[str], limit: int = 4) -> List[str]:
    """Pull readable, non-duplicated friction sentences from search snippets."""
    found: List[str] = []
    for snippet in snippets:
        for sentence in quote_candidates(snippet, snippet, limit=limit):
            if sentence not in found:
                found.append(sentence)
            if len(found) >= limit:
                return found
    return found


def research_plan(subject: str) -> List[Dict[str, List[str]]]:
    """Two rounds of queries: the pain, then first-person phrasings of it.

    Round one asks the web and the complaint channels for the persona's pain.
    Round two only runs when round one produced too little first-person
    evidence, and switches to the words people use about their own work.
    """
    segment = _segment(subject)
    keywords = _keywords(subject)
    anchors = _persona_terms(subject)
    core = " ".join(keywords[:4]) or subject
    # A persona word in the complaint query finds the right speakers; without
    # it the channels return employees and tool chatter.
    persona_hint = anchors[0] if anchors else ""
    complaint_core = f"{persona_hint} {core}".strip() if persona_hint else core

    return [
        {
            "web": [
                f"{subject} customer pain points problems",
                f"{segment} complaints frustrating manual workarounds",
            ],
            "complaints": [_clean(complaint_core), f"{complaint_core} late payment"],
        },
        {
            "web": [f"{core} frustrating manual tedious workarounds"],
            "complaints": [
                f"{complaint_core} I hate",
                f"{complaint_core} I waste hours",
            ],
        },
    ]


def _passages_from_text(text: str, subject: str, limit: int = QUOTES_PER_PAGE) -> List[str]:
    """Quotable sentences from text that is already plain (API bodies).

    Hacker News comments and forum posts are short and often unpunctuated, so
    they get the comment shape thresholds and may lean on the brief's problem
    words instead of needing two friction words of their own.
    """
    return quote_candidates(
        text,
        subject,
        limit=limit,
        min_chars=_COMMENT_MIN_CHARS,
        min_words=_COMMENT_MIN_WORDS,
        require_ending=False,
        problem_terms=_keywords(subject),
    )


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
    rounds: List[Dict[str, Any]] = []
    candidates: List[Dict[str, str]] = []
    per_source: Dict[str, List[str]] = {}
    seen_urls: set[str] = set()
    pages_attempted = 0
    pages_crawled = 0
    pages_failed = 0
    complaints_read = 0
    complaints_quoted = 0
    persona_filtered = 0
    channel_stats = _new_channel_stats()
    anchors = _persona_terms(subject)
    problem_terms = _keywords(subject)
    vector_store = "none"
    embedder_name = "none"
    dimension = 0
    index_info: Dict[str, Any] = {}
    web_search_available = bool(settings.web_search_enabled)
    complaints_available = bool(settings.complaint_sources_enabled)

    if use_web_search and web_search_available:
        agent = WebResearchAgent()
        plan = research_plan(subject)

        for round_index, step in enumerate(plan[:MAX_ROUNDS]):
            round_queries = list(step["web"]) + list(step["complaints"])
            queries.extend(round_queries)
            round_start = _snapshot_channels(channel_stats)

            # Retrieve: web search and first-person channels in parallel.
            web_tasks = [agent.search(query, limit=6) for query in step["web"]]
            complaint_tasks = [
                search_complaints(query, COMPLAINTS_PER_QUERY)
                for query in (step["complaints"] if complaints_available else [])
            ]
            results = await asyncio.gather(
                *web_tasks, *complaint_tasks, return_exceptions=True
            )
            web_results = [
                result for result in results[: len(web_tasks)] if isinstance(result, list)
            ]
            complaint_results = [
                result for result in results[len(web_tasks) :] if isinstance(result, list)
            ]

            # Web results become pages to crawl.
            fresh: List[Dict[str, str]] = []
            for items in web_results:
                for result in items:
                    url = (result.get("url") or "").strip()
                    if not url or url in seen_urls:
                        continue
                    seen_urls.add(url)
                    item = {
                        "title": _clean(result.get("title") or _domain(url))[:200],
                        "url": url,
                        "snippet": _clean(result.get("snippet") or "")[:400],
                        "source": _domain(url),
                    }
                    evidence.append(item)
                    fresh.append(item)
                    if len(evidence) >= MAX_RESULTS * (round_index + 1):
                        break

            pages = await _crawl_pages(crawl_targets(fresh, MAX_PAGES))
            pages_attempted += len(pages)
            crawled_by_url = {page["url"]: page for page in pages}
            for item in fresh:
                page = crawled_by_url.get(item["url"])
                if page is None:
                    continue
                markdown = page.get("markdown") or ""
                source = item.get("source") or _domain(item["url"])
                if page.get("error") or not markdown.strip():
                    pages_failed += 1
                    # A failed crawl still leaves the snippet: keep it only when
                    # it describes friction, and label where it came from.
                    snippet_candidates = quote_candidates(
                        item.get("snippet", ""),
                        subject,
                        limit=2,
                        problem_terms=problem_terms,
                    )
                    _bump_channel(channel_stats, "web", "posts_read")
                    if snippet_candidates:
                        item["method"] = "search_snippet"
                        per_source[item["url"]] = snippet_candidates
                        _bump_channel(channel_stats, "web", "posts_quoted")
                        _bump_channel(
                            channel_stats, "web", "quotes_kept", len(snippet_candidates)
                        )
                        candidates.extend(
                            {
                                "text": text,
                                "url": item["url"],
                                "source": source,
                                "channel": "web",
                            }
                            for text in snippet_candidates
                        )
                    continue
                # Persona gate: a page has to be about this customer before any
                # of its sentences can be quoted as theirs.
                if not _persona_match(
                    f"{item.get('title') or ''} {page.get('title') or ''} {markdown[:4000]}",
                    anchors,
                ):
                    persona_filtered += 1
                    if item in evidence:
                        evidence.remove(item)
                    continue
                pages_crawled += 1
                _bump_channel(channel_stats, "web", "posts_read")
                method = str(page.get("method") or "http_fetch")
                if method not in methods:
                    methods.append(method)
                item["crawled"] = True
                item["method"] = method
                item["page_chars"] = len(markdown)
                page_candidates = quote_candidates(
                    markdown, subject, problem_terms=problem_terms
                )
                if page_candidates:
                    per_source[item["url"]] = page_candidates
                    _bump_channel(channel_stats, "web", "posts_quoted")
                    _bump_channel(
                        channel_stats, "web", "quotes_kept", len(page_candidates)
                    )
                    candidates.extend(
                        {
                            "text": text,
                            "url": item["url"],
                            "source": source,
                            "channel": "web",
                        }
                        for text in page_candidates
                    )

            # First-person channels hand back the page's own words.
            round_complaints = 0
            for items in complaint_results:
                for item in items:
                    url = item["url"]
                    if url in seen_urls:
                        continue
                    seen_urls.add(url)
                    if not _persona_match(
                        f"{item.get('title') or ''} {item.get('text') or ''}", anchors
                    ):
                        # First-person, but someone else's job.
                        persona_filtered += 1
                        continue
                    complaints_read += 1
                    round_complaints += 1
                    channel = _channel_of(item["method"])
                    _bump_channel(channel_stats, channel, "posts_read")
                    if item["method"] not in methods:
                        methods.append(item["method"])
                    quotes_found = [
                        text
                        for text in _passages_from_text(item.pop("text"), subject, limit=3)
                        if _problem_match(text, problem_terms)
                    ]
                    if not quotes_found:
                        # A post that yields no usable sentence is noise in the
                        # artifact; it was read, and the trace still counts it.
                        continue
                    entry = {**item, "crawled": True}
                    evidence.append(entry)
                    complaints_quoted += len(quotes_found)
                    per_source[url] = quotes_found
                    _bump_channel(channel_stats, channel, "posts_quoted")
                    _bump_channel(channel_stats, channel, "quotes_kept", len(quotes_found))
                    candidates.extend(
                        {
                            "text": text,
                            "url": url,
                            "source": entry["source"],
                            "channel": channel,
                        }
                        for text in quotes_found
                    )

            first_person_passages = sum(
                1 for candidate in candidates if _is_first_person(candidate["text"])
            )
            enough = first_person_passages >= MIN_FIRST_PERSON
            last_round = round_index == min(len(plan), MAX_ROUNDS) - 1
            rounds.append(
                {
                    "round": round_index + 1,
                    "web_queries": list(step["web"]),
                    "complaint_queries": list(step["complaints"])
                    if complaints_available
                    else [],
                    "web_results": len(fresh),
                    "complaints_read": round_complaints,
                    "channels": _channel_delta(channel_stats, round_start),
                    "passages": len(candidates),
                    "first_person_passages": first_person_passages,
                    "decision": "enough first-person evidence"
                    if enough
                    else ("reformulated" if not last_round else "stopped: round limit"),
                }
            )
            if enough or last_round:
                break

        # Index + retrieve: Qdrant ranks every passage against the brief, with
        # the project's embedder, then first-person friction wins the top.
        if candidates:
            similarities, index_info = rank_passages(candidates, subject)
            vector_store = str(index_info.get("vector_store") or "lexical")
            embedder_name = str(index_info.get("embedder") or "none")
            dimension = int(index_info.get("dimension") or 0)
            ranked = rank_quotes(candidates, subject, similarities)
            quotes = [candidate["text"] for candidate in ranked]
            # Which channel actually survived the filter and the quote cap.
            for candidate in ranked:
                _bump_channel(
                    channel_stats, str(candidate.get("channel") or "web"), "quotes_in_draft"
                )
            for item in evidence:
                own = [text for text in quotes if text in per_source.get(item["url"], [])]
                if own:
                    item["quotes"] = own[:QUOTES_PER_SOURCE]
                    item["quote"] = own[0]
                    item["first_person"] = any(_is_first_person(text) for text in own)

    first_person_quotes = sum(1 for quote in quotes if _is_first_person(quote))
    draft = DraftWriterAgent().write_draft(
        brief,
        evidence,
        web_search_available,
        quotes=quotes,
        pages_crawled=pages_crawled,
        first_person_quotes=first_person_quotes,
    )
    grounded = bool(draft.pop("grounded", False))
    used_web = bool(evidence)

    if quotes and (pages_crawled or complaints_read):
        read: List[str] = []
        if pages_crawled:
            read.append(f"{pages_crawled} crawled page{'s' if pages_crawled != 1 else ''}")
        if complaints_read:
            read.append(
                f"{complaints_read} first-person post{'s' if complaints_read != 1 else ''}"
            )
        spoken = (
            f", {first_person_quotes} in the customer's own words"
            if first_person_quotes
            else ""
        )
        from_posts = (
            f", {complaints_quoted} straight from comments and posts"
            if complaints_quoted
            else ""
        )
        note = (
            f"Read {' and '.join(read)} and quoted {len(quotes)} friction "
            f"sentence{'s' if len(quotes) != 1 else ''}{from_posts}{spoken}. "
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
        # The agentic RAG trace: what was planned, retrieved, embedded and quoted.
        "retrieval": {
            "queries": queries,
            "pages_attempted": pages_attempted,
            "pages_crawled": pages_crawled,
            "pages_failed": pages_failed,
            "complaints_read": complaints_read,
            "complaints_quoted": complaints_quoted,
            # Per-channel read/kept/used counts: the numbers that decide whether
            # a channel earns its place in the scan.
            "channels": {
                name: values
                for name, values in channel_stats.items()
                if any(values.values())
            },
            "persona_anchors": anchors,
            "persona_filtered": persona_filtered,
            "quotes": len(quotes),
            "first_person_quotes": first_person_quotes,
            "crawl_methods": methods,
            "vector_store": vector_store,
            "embedder": embedder_name,
            "dimension": dimension,
            "passages": len(candidates),
            "rounds": rounds,
        },
    }
