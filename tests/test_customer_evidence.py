"""Customer drafts are grounded by crawled pages, not by trusting snippets."""
from __future__ import annotations

import pytest

from src.integrations.hooks import firebase_fields
from src.research import customer_draft
from src.research.customer_draft import quotes_from_text

BRIEF = "Make a customer profile for freelance designers who hate invoicing"


async def _no_complaints(query: str, limit: int = 4):
    """These tests are about crawled pages, not the first-person channels."""
    return []

# A page with real friction, one marketing pitch and one heading-shaped question.
PAGE = """
# Invoicing for freelancers

How do freelancers handle invoicing?

Freelance designers waste six hours every month rebuilding the same invoice in spreadsheets.
Clients pay late because nobody chases the overdue balance until the end of the quarter.

Sign up for our pricing plans and get validated leads for your studio.
"""


class _FakeFrictionSearch:
    async def search(self, query: str, limit: int = 4):
        return [
            {
                "title": "Freelancers lose hours to invoicing",
                "url": "https://a.example/invoicing",
                "snippet": "Freelance designers waste hours rebuilding invoices by hand in spreadsheets every month.",
            },
            {
                "title": "Freelancers with late-paying clients",
                "url": "https://b.example/late",
                "snippet": "Clients pay late because nobody chases the overdue balance until the quarter ends.",
            },
        ]


class _FakeSearch:
    async def search(self, query: str, limit: int = 4):
        return [
            {
                "title": "Freelancers lose hours to invoicing",
                "url": "https://a.example/invoicing",
                "snippet": "Marketing blurb about pricing.",
            },
            {
                "title": "Freelancers with late-paying clients",
                "url": "https://b.example/late",
                "snippet": "More marketing.",
            },
        ]


def test_crawl_budget_spreads_across_domains():
    from src.research.customer_draft import crawl_targets

    items = [
        {
            "title": f"result {index}",
            "url": f"https://bigideasdb.com/{index}",
            "snippet": "",
            "source": "bigideasdb.com",
        }
        for index in range(5)
    ] + [
        {
            "title": "other",
            "url": "https://other.example/pain",
            "snippet": "",
            "source": "other.example",
        }
    ]

    targets = crawl_targets(items)

    assert [target["url"] for target in targets][:2] == [
        "https://bigideasdb.com/0",
        "https://other.example/pain",
    ]
    assert len(targets) == min(len(items), customer_draft.MAX_PAGES)


@pytest.mark.asyncio
async def test_a_blocked_page_falls_back_to_a_labelled_snippet_quote(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _FakeFrictionSearch())
    monkeypatch.setattr(customer_draft, "search_complaints", _no_complaints)

    async def rate_limited(url: str):
        raise RuntimeError("HTTP 429")

    monkeypatch.setattr(customer_draft.crawler, "scrape_url", rate_limited)

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    assert result["retrieval"]["pages_crawled"] == 0
    assert result["grounded"] is True
    assert "snippets" in result["note"]
    assert all(item.get("method") == "search_snippet" for item in result["evidence"])
    assert all(item.get("quote") for item in result["evidence"])
    assert not any(item.get("crawled") for item in result["evidence"])


def test_fragments_and_advice_are_not_quoted():
    fragment = "late invoices and chase clients until the balance clears"
    advice = (
        "Want me to send a quick change order? This makes the cost visible in real "
        "time instead of surprising clients later."
    )

    assert quotes_from_text(fragment, BRIEF) == []
    assert quotes_from_text(advice, BRIEF) == []


def test_navigation_runs_are_not_quoted():
    nav = "Free tools Invoice templates Late fees by state Guides Contact us Terms Privacy."

    assert quotes_from_text(nav, BRIEF) == []


def test_saved_profile_keeps_its_evidence():
    from fastapi.testclient import TestClient

    from src.api.app import app

    client = TestClient(app)
    saved = client.post(
        "/api/customers",
        json={
            "name": "Freelance designers",
            "pain_points": ["Clients pay late."],
            "evidence": [
                {
                    "url": "https://a.example/invoicing",
                    "title": "Invoicing for freelancers",
                    "quote": "Clients pay late.",
                    "quotes": ["Clients pay late."],
                    "source": "a.example",
                    "method": "http_fetch",
                }
            ],
        },
    )
    assert saved.status_code == 200
    profile = saved.json()["profile"]
    assert profile["evidence"][0]["quote"] == "Clients pay late."
    assert profile["evidence"][0]["url"] == "https://a.example/invoicing"
    assert profile["evidence"][0]["quotes"] == ["Clients pay late."]
    client.delete(f"/api/customers/{profile['id']}")


def test_marketing_hero_is_not_quoted():
    hero = (
        "Lightweight Invoicing for freelancers Platform Replace your "
        "spreadsheet-and-email chaos with a single app."
    )

    assert quotes_from_text(hero, BRIEF) == []


def test_quotes_skip_pitches_and_headings():
    quotes = quotes_from_text(PAGE, BRIEF)

    assert quotes, "the crawled page describes friction"
    assert any("spreadsheets" in quote or "late" in quote for quote in quotes)
    assert not any("Sign up" in quote for quote in quotes)
    assert not any(quote.startswith("How do") for quote in quotes)


@pytest.mark.asyncio
async def test_crawl_grounds_the_profile_in_quotes(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _FakeSearch())
    monkeypatch.setattr(customer_draft, "search_complaints", _no_complaints)

    async def fake_scrape(url: str):
        return {
            "url": url,
            "markdown": PAGE,
            "metadata": {"title": "Invoicing for freelancers"},
            "source": "firecrawl_live",
            "timestamp": "2026-12-05T00:00:00+00:00",
        }

    monkeypatch.setattr(customer_draft.crawler, "scrape_url", fake_scrape)

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    assert result["grounded"] is True
    assert result["retrieval"]["pages_attempted"] == 2
    assert result["retrieval"]["pages_crawled"] == 2
    assert result["retrieval"]["crawl_methods"] == ["firecrawl_live"]
    assert result["retrieval"]["quotes"] >= 1
    assert "quoted" in result["note"]

    quotes = [item.get("quote") for item in result["evidence"] if item.get("quote")]
    assert quotes, "every friction sentence must travel with its source"
    assert all(item.get("crawled") and item.get("method") == "firecrawl_live" for item in result["evidence"])
    assert any(
        "spreadsheets" in quote or "late" in quote for quote in quotes
    )
    pain = " ".join(result["draft"]["pain_points"]).lower()
    assert "invoice" in pain or "late" in pain


@pytest.mark.asyncio
async def test_unreadable_pages_are_reported_honestly(monkeypatch):
    monkeypatch.setattr(customer_draft.settings, "web_search_enabled", True)
    monkeypatch.setattr(customer_draft, "WebResearchAgent", lambda: _FakeSearch())
    monkeypatch.setattr(customer_draft, "search_complaints", _no_complaints)

    async def failing(url: str):
        raise RuntimeError("HTTP 403")

    monkeypatch.setattr(customer_draft.crawler, "scrape_url", failing)

    result = await customer_draft.draft_customer_profile(BRIEF, use_web_search=True)

    assert result["grounded"] is False
    assert result["retrieval"]["pages_crawled"] == 0
    assert result["retrieval"]["pages_failed"] == 2
    assert "hypotheses" in result["note"]
    assert result["evidence"] and not any(item.get("quote") for item in result["evidence"])


def test_firebase_document_carries_the_evidence():
    fields = firebase_fields(
        {
            "id": "profile-1",
            "name": "Freelance designers",
            "pain_points": ["Clients pay late."],
            "evidence": [{"url": "https://a.example", "quote": "Clients pay late."}],
        },
        "brief",
    )

    assert fields["profile_id"] == {"stringValue": "profile-1"}
    assert fields["pain_points"]["arrayValue"]["values"] == [{"stringValue": "Clients pay late."}]
    quoted = fields["evidence"]["arrayValue"]["values"][0]["stringValue"]
    assert "https://a.example" in quoted and "Clients pay late." in quoted
