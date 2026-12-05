"""Route-level tests for the App Store API and its user scoping."""
import pytest
from fastapi.testclient import TestClient

from src.api.app import app
from src.appstore.service import appstore_service
from src.data.appstore import AppSummary, SearchOutcome

client = TestClient(app)


class FakeClient:
    def __init__(self):
        self.searches = []

    async def lookup(self, ids, country):
        return {
            str(app_id): AppSummary(
                id=str(app_id),
                name="Habit Tracker",
                developer="InnerGrow",
                icon_url="https://example.com/icon.png",
                rating_count=149_315,
                genre="Productivity",
                store_url=f"https://apps.apple.com/us/app/habit-tracker/id{app_id}",
            )
            for app_id in ids
        }

    async def search(self, phrase, storefront):
        self.searches.append((phrase, storefront))
        return SearchOutcome(
            phrase=phrase,
            storefront=storefront,
            result_ids=["900001", "900002", "900003"],
            top=[
                AppSummary(id="900001", name="Habit Tracker", rating_count=149_315),
                AppSummary(id="900002", name="Daily Planner", subtitle="Habit tracker", rating_count=9_000),
                AppSummary(id="900003", name="Routine Builder", subtitle="Habit tracker", rating_count=1_200),
            ],
        )


@pytest.fixture
def fake_client(monkeypatch):
    fake = FakeClient()
    monkeypatch.setattr(appstore_service, "client", fake)
    return fake


def test_markets_are_listed():
    response = client.get("/api/appstore/markets")
    assert response.status_code == 200
    markets = response.json()["markets"]
    assert len(markets) >= 40
    us = next(row for row in markets if row["code"] == "us")
    assert us["storefront_id"] == 143441
    assert us["header"] == "143441-1,29"


def test_opportunity_scan_reuses_todays_measurements(fake_client):
    """A repeated radar scan is served from the SERP cache, not Apple."""
    payload = {"categories": ["health"], "storefronts": ["us"]}

    first = client.post("/api/appstore/opportunities", json=payload)
    assert first.status_code == 200, first.text
    searches_after_first = len(fake_client.searches)

    second = client.post("/api/appstore/opportunities", json=payload)
    assert second.status_code == 200, second.text
    assert len(fake_client.searches) == searches_after_first
    assert second.json()["cache"]["pairs_cached"] > 0
    assert second.json()["cache"]["pairs_searched"] == 0
    assert second.json()["cache"]["served_from"] == "memory"
    assert second.json()["cache"]["pairs_total"] >= 1
    assert second.json()["elapsed_ms"] >= 0
    assert second.json()["top"] == first.json()["top"]


def test_tracking_flow(fake_client):
    added = client.post(
        "/api/appstore/apps",
        json={"input": "https://apps.apple.com/us/app/habit-tracker/id900001", "markets": ["us", "de"]},
    )
    assert added.status_code == 200, added.text
    app_id = added.json()["app"]["app_id"]
    assert app_id == "900001"

    term = client.post(
        "/api/appstore/terms",
        json={"app_id": app_id, "storefront": "us", "text": "habit tracker"},
    )
    assert term.status_code == 200, term.text

    assert client.get("/api/appstore/apps").json()["apps"][0]["app_id"] == app_id

    checked = client.post(
        "/api/appstore/check",
        json={"app_id": app_id, "force": True, "max_pairs": 2},
    )
    assert checked.status_code == 200, checked.text
    assert checked.json()["pairs_checked"] == 1

    board = client.get(f"/api/appstore/board?app_id={app_id}").json()
    cell = board["rows"][0]["cells"]["us"]
    assert cell["verdict"] in {"own", "dead", "push"}
    assert cell["volume"] is not None

    detail = client.get(
        f"/api/appstore/term?app_id={app_id}&text=habit%20tracker&storefront=us",
    )
    assert detail.status_code == 200
    assert detail.json()["top"][0]["name"] == "Habit Tracker"

    query = client.post(
        "/api/appstore/query",
        json={"query": "habit tracker", "storefronts": ["us"]},
    )
    assert query.status_code == 200, query.text
    assert query.json()["markets"][0]["volume"] is not None
    assert "related_products" in query.json()


def test_scan_never_looks_at_more_pairs_than_the_budget(fake_client):
    """MAX_SCAN_SEARCHES is a hard cap, not a per-category hint."""
    payload = {
        "categories": [
            "zorblat widget emporium",
            "quux gadget bazaar",
            "fleem device depot",
            "blorpt tool outlet",
            "snarf gizmo corner",
        ],
        "storefronts": ["us", "de", "jp"],
        "max_phrases_per_market": 10,
        "force": True,
    }
    before = len(fake_client.searches)
    response = client.post("/api/appstore/opportunities", json=payload)
    assert response.status_code == 200, response.text
    fetched = len(fake_client.searches) - before
    assert fetched > 0
    assert fetched <= 12
    assert response.json()["cache"]["pairs_total"] <= 12
    assert response.json()["cache"]["pairs_searched"] == fetched


def test_force_scan_bypasses_both_cache_layers(fake_client):
    payload = {
        "categories": ["zonk hosepipe"],
        "storefronts": ["us"],
        "max_phrases_per_market": 2,
    }
    first = client.post("/api/appstore/opportunities", json=payload)
    assert first.status_code == 200, first.text
    second = client.post("/api/appstore/opportunities", json=payload)
    assert second.json()["cache"]["served_from"] == "memory"

    before = len(fake_client.searches)
    forced = client.post("/api/appstore/opportunities", json={**payload, "force": True})
    assert forced.status_code == 200, forced.text
    assert len(fake_client.searches) > before
    assert forced.json()["cache"]["served_from"] == "live"
    assert forced.json()["cache"]["memory_hit"] is False
    assert forced.json()["cache"]["forced"] is True
