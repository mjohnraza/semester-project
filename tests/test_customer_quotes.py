"""Quote selection prefers the customer's own words, and Qdrant ranks the scan."""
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


def test_advice_about_late_payments_is_not_quoted():
    assert quotes_from_text(ADVICE_PAGE, BRIEF) == []


def test_advice_is_dropped_and_first_person_friction_leads():
    quotes = quotes_from_text(FIRST_PERSON_PAGE, BRIEF)

    assert len(quotes) == 2
    assert not any("resolves most" in quote for quote in quotes)
    for quote in quotes:
        assert customer_draft._is_first_person(quote)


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


def test_qdrant_ranks_passages_against_the_brief():
    pytest.importorskip("qdrant_client")
    from src.research.evidence_index import brief_similarity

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

    scores = brief_similarity(passages, "freelance designers who hate invoicing")

    assert scores
    assert (
        scores["I waste hours chasing late invoices every month."]
        > scores["Our office plant needs watering on Tuesdays."]
    )


class _Search:
    async def search(self, query: str, limit: int = 4):
        return [
            {"title": "Freelancers lose hours to invoicing", "url": "https://a.example/i", "snippet": ""},
            {"title": "Late paying clients", "url": "https://b.example/l", "snippet": ""},
        ]


SECOND_PAGE = """
I hate asking clients for money, so my invoices sit unsent for weeks.
The admin around invoicing costs me a whole day every month.
Clients pay late and I spend hours chasing them over email.
"""


async def _scrape(url: str):
    return {
        "url": url,
        "markdown": MULTI_PAGE if "a.example" in url else SECOND_PAGE,
        "metadata": {"title": "Invoicing for freelancers"},
        "source": "http_fetch",
        "timestamp": "2026-12-05T00:00:00+00:00",
    }


@pytest.mark.asyncio
async def test_scan_reports_qdrant_and_quotes_more_than_one_sentence(monkeypatch):
    pytest.importorskip("qdrant_client")
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _scrape)

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    assert result["retrieval"]["vector_store"] == "qdrant"
    assert result["retrieval"]["quotes"] > 2
    quoted = [quote for item in result["evidence"] for quote in item.get("quotes") or []]
    assert len(quoted) > 2
    assert all(item.get("quote") for item in result["evidence"])


@pytest.mark.asyncio
async def test_missing_vector_store_falls_back_to_lexical_ranking(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _Search())
    monkeypatch.setattr(customer_draft.crawler, "scrape_url", _scrape)
    monkeypatch.setattr(customer_draft, "brief_similarity", lambda passages, brief: {})

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    assert result["retrieval"]["vector_store"] == "lexical"
    assert result["retrieval"]["quotes"] > 2
