"""Customer-profile drafts are hypotheses, never silently saved profiles."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.research.customer_draft import build_draft, draft_customer_profile

client = TestClient(app)

BRIEF = "Make a customer profile for freelance designers who hate invoicing"


@pytest.mark.asyncio
async def test_draft_works_without_live_web_and_says_so():
    result = await draft_customer_profile(BRIEF, use_web_search=True)

    assert result["web_search_available"] is False
    assert result["web_search_used"] is False
    assert result["evidence"] == []
    assert "disabled" in result["note"].lower()

    draft = result["draft"]
    assert draft["name"]
    assert draft["segment"]
    assert len(draft["pain_points"]) >= 2
    assert len(draft["symptoms"]) >= 2
    assert draft["root_cause"]
    # Honesty: a draft is a hypothesis and the inspiration is cited, not claimed.
    assert "hypothesis" in draft["root_cause"].lower()
    assert result["inspiration"] == "https://bigideasdb.com/"
    assert "bigideasdb.com" in draft["notes"]


def test_build_draft_turns_evidence_into_labelled_fields():
    evidence = [
        {
            "title": "Freelancers lose hours to invoicing",
            "url": "https://example.com/invoicing",
            "snippet": "Freelancers rebuild the same invoice by hand in spreadsheets every month.",
            "source": "example.com",
        }
    ]
    draft = build_draft(BRIEF, evidence, web_search_available=True)

    assert "live web result" in draft["notes"]
    assert any("spreadsheet" in item.lower() for item in draft["symptoms"])


def test_draft_endpoint_does_not_save_a_profile():
    before = client.get("/api/customers").json()["count"]

    response = client.post(
        "/api/customers/draft",
        json={"brief": BRIEF, "use_web_search": True},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["draft"]["name"]
    assert data["draft"]["pain_points"]

    after = client.get("/api/customers").json()["count"]
    assert after == before, "a draft must never be saved before human approval"


def test_approving_the_draft_saves_it_through_the_profile_endpoint():
    draft = client.post(
        "/api/customers/draft",
        json={"brief": BRIEF, "use_web_search": False},
    ).json()["draft"]

    saved = client.post("/api/customers", json=draft)
    assert saved.status_code == 200
    profile = saved.json()["profile"]
    assert profile["name"] == draft["name"]
    assert profile["pain_points"] == draft["pain_points"]
    assert "Build a digital product for" in saved.json()["brief"]
