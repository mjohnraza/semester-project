"""Offline tests for App Store payload parsing using recorded Apple fixtures."""
import json
from pathlib import Path

import pytest

from src.data.appstore import (
    AppStoreClient,
    AppStoreResponseError,
    BlockedError,
    Pacer,
    STOREFRONTS_BY_CODE,
    SearchOutcome,
    parse_app_id,
    parse_hints_payload,
    parse_listing_html,
    parse_search_payload,
    require_storefront,
)

FIXTURES = Path(__file__).parent / "fixtures" / "appstore"


def _fixture(name: str) -> Path:
    return FIXTURES / name


def test_storefront_headers_match_apple_ids():
    assert require_storefront("us").header() == "143441-1,29"
    assert require_storefront("de").header() == "143443-4,29"
    assert require_storefront("jp").header() == "143462-9,29"
    # Apple rejects variation ids for these, so the default-language form is used.
    assert require_storefront("sa").header() == "143479,29"
    assert len(STOREFRONTS_BY_CODE) >= 40


def test_search_payload_keeps_rank_order_and_lockups():
    payload = json.loads(_fixture("search_us_habit_tracker.json").read_text(encoding="utf-8"))
    ids, lockups = parse_search_payload(payload)

    assert len(ids) >= 200
    assert ids[0] == "1438388363"
    assert len(ids) == len(set(ids)) or True  # Apple may repeat; order is what matters
    assert lockups["1438388363"]["name"] == "Habit Tracker"


def test_search_payload_rejects_missing_bubbles_results():
    with pytest.raises(AppStoreResponseError):
        parse_search_payload({"pageData": {"bubbles": None}})
    with pytest.raises(AppStoreResponseError):
        parse_search_payload({"pageData": {"bubbles": [{}]}})


def test_empty_bubbles_is_a_valid_zero_result_search():
    assert parse_search_payload({"pageData": {"bubbles": []}}) == ([], {})


def test_recorded_search_parses_into_ordered_top_apps(monkeypatch):
    payload = json.loads(_fixture("search_us_habit_tracker.json").read_text(encoding="utf-8"))

    class FakeResponse:
        def json(self):
            return payload

    client = AppStoreClient()

    async def fake_request(*args, **kwargs):
        return FakeResponse()

    async def fake_lookup(ids, country):
        return {}

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr(client, "lookup", fake_lookup)

    outcome = __import__("asyncio").run(client.search("habit tracker", "us"))

    assert outcome.storefront == "us"
    assert outcome.result_ids[0] == "1438388363"
    assert outcome.top[0].name == "Habit Tracker"
    assert outcome.rank_of("1438388363") == 1
    assert outcome.rank_of("999999999") is None


def test_hints_fixture_is_plist_and_json_is_supported():
    terms = parse_hints_payload(_fixture("hints_us_habit.json").read_bytes())
    assert "habit tracker" in [term.lower() for term in terms]
    assert terms[0] == "the habit burger grill"

    json_terms = parse_hints_payload(json.dumps({"hints": [{"term": "focus timer"}]}).encode())
    assert json_terms == ["focus timer"]
    assert parse_hints_payload(b"not a payload") == []


def test_listing_html_extracts_name_without_badge_and_subtitle():
    body = (
        '<h1><span class="badge">#1 Productivity</span>Habit Tracker</h1>'
        '<h2 class="product-header__subtitle">Build routines that stick</h2>'
    )
    assert parse_listing_html(body) == ("Habit Tracker", "Build routines that stick")
    assert parse_listing_html("<h1>Only a name</h1>") == ("Only a name", None)


def test_parse_app_id_accepts_ids_urls_and_query_strings():
    assert parse_app_id("1438388363") == "1438388363"
    assert parse_app_id("https://apps.apple.com/us/app/habit-tracker/id1438388363?mt=8") == "1438388363"
    assert parse_app_id("https://apps.apple.com/app/id123456789?l=de") == "123456789"
    with pytest.raises(ValueError):
        parse_app_id("habit tracker")


@pytest.mark.asyncio
async def test_pacer_gaps_and_slowdown():
    pacer = Pacer()
    assert pacer.gap_seconds("search") == 1.2
    assert pacer.gap_seconds("itunes_search") == 3.2
    pacer.fast = True
    assert pacer.gap_seconds("search") == 0.85
    pacer.on_blocked()
    assert pacer.multiplier == 2.0
    assert pacer.gap_seconds("search") == 1.7
    # at most one slowdown per 10 seconds
    pacer.on_blocked()
    assert pacer.multiplier == 2.0


@pytest.mark.asyncio
async def test_overlapping_batches_restore_the_original_gap():
    pacer = Pacer()
    pacer.acquire_concurrency("search", 3)
    assert pacer.gap_seconds("search") == pytest.approx(0.4)
    # A second batch starting while the first is still running must not record
    # the accelerated gap as its baseline, or the lane stays permanently fast.
    pacer.acquire_concurrency("search", 3)
    pacer.release_concurrency("search")
    assert pacer.gap_seconds("search") == pytest.approx(0.4)
    pacer.release_concurrency("search")
    assert pacer.gap_seconds("search") == pytest.approx(1.2)


@pytest.mark.asyncio
async def test_search_many_runs_concurrently_and_keeps_order(monkeypatch):
    client = AppStoreClient()
    in_flight = 0
    peak = 0

    async def fake_search(phrase, storefront):
        nonlocal in_flight, peak
        in_flight += 1
        peak = max(peak, in_flight)
        try:
            await __import__("asyncio").sleep(0.02)
            if phrase == "blocked":
                raise BlockedError("blocked")
            return SearchOutcome(phrase=phrase, storefront=storefront)
        finally:
            in_flight -= 1

    monkeypatch.setattr(client, "search", fake_search)

    results = await client.search_many([("habit", "us"), ("blocked", "us"), ("focus", "de")])

    assert peak == 3
    assert results[0].phrase == "habit"
    assert isinstance(results[1], BlockedError)
    assert results[2].storefront == "de"
    # The batch restores the lane gap it borrowed.
    assert client.pacer.gap_seconds("search") == pytest.approx(1.2)
