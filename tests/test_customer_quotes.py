"""Quote selection prefers the customer's own words; the loop is agentic."""
from __future__ import annotations

import pytest

from src.research import customer_draft
from src.research.customer_draft import quotes_from_text, rank_quotes

BRIEF = "Make a customer profile for freelance designers who hate invoicing"

# Advice from an invoicing blog: mentions invoices and late payments, but it is
# a recommendation to the reader, not the reader's friction.
ADVICE_PAGE = """
A friendly nudge with the invoice re-attached resolves most late payments at this stage.
"""

FIRST_PERSON_PAGE = """
Invoicing eats my weekends: I rebuild the same invoice in spreadsheets every month.
A friendly nudge with the invoice re-attached resolves most late payments at this stage.
I waste hours chasing clients who pay late, and I hate writing reminder emails by hand.
"""

MULTI_PAGE = """
I spend every Friday rebuilding the same invoice in a spreadsheet, and I hate it.
Clients pay late because nobody chases the overdue balance until the quarter ends.
I copy the same client details into three tools and rebuild them by hand each month.
We waste hours reconciling payments at the end of every month.
My reminders go out late because the spreadsheet is out of date by then.
"""

SECOND_PAGE = """
I hate asking clients for money, so my invoices sit unsent for weeks.
The admin around invoicing costs me a whole day every month.
Clients pay late and I spend hours chasing them over email.
"""


def test_advice_about_late_payments_is_not_quoted():
    assert quotes_from_text(ADVICE_PAGE, BRIEF) == []


def test_a_described_failure_is_still_quoted():
    page = "Then the invoice sat unpaid for 30, 60, 90 days."

    assert quotes_from_text(page, BRIEF) == [page]


def test_advice_is_dropped_and_first_person_friction_leads():
    quotes = quotes_from_text(FIRST_PERSON_PAGE, BRIEF)

    assert len(quotes) == 2
    assert not any("resolves most" in quote for quote in quotes)
    for quote in quotes:
        assert customer_draft._is_first_person(quote)


def test_short_first_person_comment_can_be_quoted():
    # Hacker News and Stack Exchange comments are one short turn of speech, so
    # the filter has to accept the persona speaking about the brief's problem.
    comment = "I hate invoicing, it eats my Fridays."

    assert customer_draft._passages_from_text(comment, BRIEF, limit=1) == [comment]


def test_directives_pitches_and_hero_copy_are_rejected_by_the_rules():
    # These are rejected by grammar and intent (an instruction to the reader, a
    # claim about a product), not by a phrase remembered from one live run.
    rejected = (
        "Treat it like any other invoice: follow up at regular intervals.",
        "Be sure to include your bank details and a payment deadline.",
        "A friendly nudge that resolves most late payments at this stage.",
        "Lightweight Invoicing Platform Replace your spreadsheet with a single app.",
        "Listabot is an iOS app I've been making for tracking hours and invoicing.",
    )

    for sentence in rejected:
        assert quotes_from_text(sentence, BRIEF) == [], sentence


def test_a_page_yields_several_quotes():
    quotes = quotes_from_text(MULTI_PAGE, BRIEF)

    assert len(quotes) > 1
    assert len(quotes) <= customer_draft.QUOTES_PER_PAGE


def test_rank_quotes_puts_first_person_first():
    candidates = [
        {"text": "Clients pay late because nobody chases the overdue balance.", "url": "a", "source": "a.example"},
        {"text": "I chase late invoices by hand and I hate invoicing.", "url": "b", "source": "b.example"},
    ]

    ranked = rank_quotes(candidates, "freelance designers who hate invoicing", {})

    assert ranked[0]["text"].startswith("I chase late invoices")


def test_embedder_uses_the_project_backend():
    from src.research import evidence_index

    embedder = evidence_index.build_embedder(
        ["I hate invoicing clients who pay late.", "Late payment chasing is tiresome."]
    )

    if evidence_index.SentenceTransformer is not None and embedder.name == "sentence-transformers":
        assert embedder.dimension == 384
        vector = embedder.encode_one("invoice")
        assert len(vector) == 384
        assert abs(sum(value * value for value in vector) - 1.0) < 1e-3
    else:
        # No dense model on this machine: TF-IDF over the scan, still a real
        # vector space and still reported honestly.
        assert embedder.name == "tfidf"
        assert embedder.dimension > 0


def test_embedder_falls_back_to_tfidf_when_dense_is_unavailable(monkeypatch):
    from src.research import evidence_index

    monkeypatch.setattr(evidence_index, "SentenceTransformer", None)
    embedder = evidence_index.build_embedder(["one passage about invoices", "another about clients"])

    assert embedder.name == "tfidf"
    assert embedder.dimension > 0
    assert len(embedder.encode_one("invoice")) == embedder.dimension


def test_rank_passages_scores_through_qdrant():
    pytest.importorskip("qdrant_client")
    from src.research.evidence_index import rank_passages

    passages = [
        {
            "text": "I waste hours chasing late invoices every month.",
            "url": "https://a.example",
            "source": "a.example",
        },
        {
            "text": "Our office plant needs watering on Tuesdays.",
            "url": "https://b.example",
            "source": "b.example",
        },
    ]

    scores, info = rank_passages(passages, "freelance designers who hate invoicing")

    assert info["vector_store"] == "qdrant"
    assert info["embedder"] in {"sentence-transformers", "tfidf"}
    assert info["dimension"] > 0
    assert scores
    if info["embedder"] == "sentence-transformers":
        assert (
            scores["I waste hours chasing late invoices every month."]
            > scores["Our office plant needs watering on Tuesdays."]
        )


class _Search:
    async def search(self, query: str, limit: int = 4):
        return [
            {"title": "Freelancers lose hours to invoicing", "url": "https://a.example/i", "snippet": ""},
            {"title": "Freelancers with late-paying clients", "url": "https://b.example/l", "snippet": ""},
        ]


# Third-person prose only: nothing here is the customer speaking, so the agent
# has to go round again looking for first-person complaints.
THIRD_PERSON_PAGE = """
Freelance designers waste six hours every month rebuilding the same invoice in spreadsheets.
Clients pay late because nobody chases the overdue balance until the quarter ends.
"""


async def _third_scrape(url: str):
    return {
        "url": url,
        "markdown": THIRD_PERSON_PAGE,
        "metadata": {"title": "Invoicing for freelancers"},
        "source": "http_fetch",
        "timestamp": "2026-12-05T00:00:00+00:00",
    }


async def _scrape(url: str):
    return {
        "url": url,
        "markdown": MULTI_PAGE if "a.example" in url else SECOND_PAGE,
        "metadata": {"title": "Invoicing for freelancers"},
        "source": "http_fetch",
        "timestamp": "2026-12-05T00:00:00+00:00",
    }


async def _no_complaints(query: str, limit: int = 4):
    return []


def _complaints(*texts: str):
    """A fake first-person channel: Hacker News comments written by the customer."""

    async def search(query: str, limit: int = 4):
        return [
            {
                "title": "Ask HN: how do you handle invoicing?",
                "url": f"https://news.ycombinator.com/item?id={index}",
                "snippet": text[:400],
                "text": text,
                "source": "news.ycombinator.com",
                "method": "hn_comment",
            }
            for index, text in enumerate(texts)
        ]

    return search


@pytest.mark.asyncio
async def test_scan_reports_qdrant_and_quotes_more_than_one_sentence(monkeypatch):
    pytest.importorskip("qdrant_client")
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _scrape)
    monkeypatch.setattr(customer_draft, "search_complaints", _no_complaints)

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    retrieval = result["retrieval"]
    assert retrieval["vector_store"] == "qdrant"
    assert retrieval["embedder"] in {"sentence-transformers", "tfidf"}
    assert retrieval["dimension"] > 0
    assert retrieval["passages"] > 0
    assert retrieval["quotes"] > 2
    quoted = [quote for item in result["evidence"] for quote in item.get("quotes") or []]
    assert len(quoted) > 2
    assert all(item.get("quote") for item in result["evidence"])


@pytest.mark.asyncio
async def test_first_person_complaints_lead_the_profile(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _scrape)
    monkeypatch.setattr(
        customer_draft,
        "search_complaints",
        _complaints(
            "I hate invoicing freelance clients who pay late, and I waste hours chasing them every month.",
            "I spend every Friday rebuilding invoices for my design clients in a spreadsheet.",
        ),
    )

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    retrieval = result["retrieval"]
    assert retrieval["complaints_read"] == 2
    assert retrieval["first_person_quotes"] >= 2
    assert result["draft"]["pain_points"][0].startswith("I hate invoicing")
    assert any(item.get("method") == "hn_comment" for item in result["evidence"])
    assert all(
        item.get("first_person")
        for item in result["evidence"]
        if item.get("method") == "hn_comment" and item.get("quotes")
    )
    # Enough first-person evidence means no second round.
    assert len(retrieval["rounds"]) == 1
    assert retrieval["rounds"][0]["decision"] == "enough first-person evidence"


@pytest.mark.asyncio
async def test_off_persona_first_person_posts_are_dropped(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _scrape)
    monkeypatch.setattr(
        customer_draft,
        "search_complaints",
        _complaints(
            "My employer said I have to copy every invoice line into excel and I hate it.",
        ),
    )

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    retrieval = result["retrieval"]
    assert retrieval["persona_filtered"] >= 1
    assert retrieval["complaints_read"] == 0
    assert not any(item.get("method") == "hn_comment" for item in result["evidence"])
    assert not any("employer" in quote.lower() for quote in result["draft"]["pain_points"])


@pytest.mark.asyncio
async def test_agent_reformulates_when_first_person_evidence_is_thin(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _third_scrape)
    monkeypatch.setattr(customer_draft, "search_complaints", _no_complaints)

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    rounds = result["retrieval"]["rounds"]
    assert len(rounds) == customer_draft.MAX_ROUNDS
    assert rounds[0]["decision"] == "reformulated"
    assert rounds[0]["complaint_queries"]
    assert rounds[1]["decision"] in {"enough first-person evidence", "stopped: round limit"}


@pytest.mark.asyncio
async def test_missing_vector_store_falls_back_to_lexical_ranking(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _scrape)
    monkeypatch.setattr(customer_draft, "search_complaints", _no_complaints)
    monkeypatch.setattr(customer_draft, "rank_passages", lambda passages, query: ({}, {}))

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    assert result["retrieval"]["vector_store"] == "lexical"
    assert result["retrieval"]["quotes"] > 2
