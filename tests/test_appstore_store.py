"""Tests for App Store storage, user scoping, on-demand checks and the board."""
import pytest

from src.appstore.service import AppStoreService
from src.appstore.store import AppStoreStore
from src.data.appstore import AppSummary, SearchOutcome


class FakeClient:
    """Offline stand-in for Apple's endpoints; records every search."""

    def __init__(self):
        self.calls = []

    async def lookup(self, ids, country):
        return {
            str(app_id): AppSummary(
                id=str(app_id),
                name="Habit Tracker",
                developer="InnerGrow",
                icon_url="https://example.com/icon.png",
                rating_count=149_315,
                genre="Productivity",
                store_url="https://apps.apple.com/us/app/habit-tracker/id111",
            )
            for app_id in ids
        }

    async def search(self, phrase, storefront):
        self.calls.append((phrase, storefront))
        top = [
            AppSummary(id="111111", name="Habit Tracker", rating_count=149_315),
            AppSummary(id="222222", name="Daily Planner", subtitle="Habit tracker", rating_count=9_000),
            AppSummary(id="333333", name="Routine Builder", subtitle="Habit tracker and goals", rating_count=1_200),
            AppSummary(id="444444", name="Recipe Box", rating_count=400),
        ]
        return SearchOutcome(
            phrase=phrase,
            storefront=storefront,
            result_ids=["111111", "222222", "333333", "444444"],
            top=top,
        )


@pytest.fixture
def store(tmp_path):
    instance = AppStoreStore(str(tmp_path / "appstore.sqlite3"))
    yield instance
    instance.close()


@pytest.fixture
def service(store):
    return AppStoreService(store=store, client=FakeClient())


@pytest.mark.asyncio
async def test_migrations_are_idempotent_and_create_all_tables(store):
    # The schema now has 2 migrations: the original 1 and the new 2 (opportunities).
    # The test still asserts the original tables exist and the migration is idempotent.
    assert store.schema_version() == 2
    assert store.migrate() == 2
    names = {
        row[0]
        for row in store._conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"appstore_apps", "appstore_concepts", "appstore_terms", "serp", "hints", "fetches", "opportunities"} <= names


@pytest.mark.asyncio
async def test_apps_and_terms_are_scoped_per_user(service, store):
    app = await service.add_app("user-a", "111111", markets=["us", "de"])
    assert app["app_id"] == "111111"
    assert app["markets"] == ["us", "de"]

    service.add_term("user-a", "111111", "us", "habit tracker")
    assert len(store.list_terms("user-a", "111111")) == 1
    assert store.list_terms("user-b", "111111") == []
    assert store.get_app("user-b", "111111") is None

    # duplicate phrases collapse onto the same row
    service.add_term("user-a", "111111", "us", "habit tracker")
    assert len(store.list_terms("user-a", "111111")) == 1


@pytest.mark.asyncio
async def test_check_measures_and_then_skips_the_same_day(service, store):
    await service.add_app("user-a", "111111", markets=["us"])
    service.add_term("user-a", "111111", "us", "habit tracker")

    first = await service.run_check("user-a", "111111")
    assert first["pairs_checked"] == 1
    assert first["pairs_skipped_today"] == 0

    serp = store.latest_serp("user-a", "habit tracker", "us")
    assert serp is not None
    assert serp["rank"] == 1
    assert serp["volume"] == 12.0
    assert serp["volume_parts"]["estimated"] is True
    assert serp["top"][0]["name"] == "Habit Tracker"
    assert serp["difficulty"] is not None

    second = await service.run_check("user-a", "111111")
    assert second["pairs_checked"] == 0
    assert second["pairs_skipped_today"] == 1

    forced = await service.run_check("user-a", "111111", force=True)
    assert forced["pairs_checked"] == 1
    assert len(store.recent_fetches("user-a")) == 2


@pytest.mark.asyncio
async def test_board_shows_measured_cells_and_honest_nulls(service):
    await service.add_app("user-a", "111111", markets=["us", "de"])
    service.add_term("user-a", "111111", "us", "habit tracker")
    service.add_term("user-a", "111111", "de", "gewohnheit tracker")

    board = service.board("user-a", "111111")
    assert [market["code"] for market in board["markets"]] == ["us", "de"]
    row = board["rows"][0]
    assert row["cells"]["us"]["verdict"] == "unchecked"
    assert row["cells"]["us"]["volume"] is None

    await service.run_check("user-a", "111111", max_pairs=1)
    board = service.board("user-a", "111111")
    assert board["rows"][0]["cells"]["us"]["checked"] is True
    assert board["rows"][0]["cells"]["us"]["verdict"] == "own"
    assert board["rows"][0]["cells"]["de"]["volume"] is None
    assert board["rows"][0]["cells"]["de"]["verdict"] == "unchecked"


@pytest.mark.asyncio
async def test_term_detail_reports_history_and_top_apps(service):
    await service.add_app("user-a", "111111", markets=["us"])
    service.add_term("user-a", "111111", "us", "habit tracker")
    await service.run_check("user-a", "111111")

    detail = service.term_detail("user-a", "111111", "habit tracker", "us")
    assert detail["verdict"] == "own"
    assert detail["history"][0]["rank"] == 1
    assert detail["top"][0]["name"] == "Habit Tracker"
    assert detail["volume_parts"]["estimated"] is True

    unknown = service.term_detail("user-a", "111111", "never measured", "us")
    assert unknown["volume"] is None
    assert unknown["verdict"] == "unchecked"


@pytest.mark.asyncio
async def test_query_market_combines_store_evidence_with_retrieval(service):
    result = await service.query_market("user-a", "vector database", ["us"])

    assert result["query"] == "vector database"
    assert result["markets"][0]["storefront"]["code"] == "us"
    assert result["markets"][0]["volume"] is not None
    assert result["markets"][0]["top"][0]["name"] == "Habit Tracker"
    # The existing retrieval pipeline still runs for the same query.
    assert isinstance(result["related_products"], list)
    assert "Apple does not publish search volume" in result["note"]
