"""Tests for the per-user saved, vault and viewing-history stores."""
import pytest

from src.data.loader import catalog
from src.data.saved_store import SavedProductsStore, VaultStore, ViewingHistoryStore


@pytest.fixture
def product():
    products = catalog.get_all()
    assert products, "seed catalog must not be empty"
    return products[0]


def test_saved_store_lifecycle_and_user_isolation(tmp_path, product):
    store = SavedProductsStore(str(tmp_path / "saved.json"))

    assert store.list_for_user("user-1") == []
    record = store.save_for_user("user-1", product.id, note="first pick")
    assert record.product_id == product.id
    assert record.note == "first pick"

    # Saving the same product again updates the note instead of duplicating.
    store.save_for_user("user-1", product.id, note="updated")
    records = store.list_for_user("user-1")
    assert len(records) == 1
    assert records[0].note == "updated"

    # Another user sees nothing.
    assert store.list_for_user("user-2") == []

    assert store.remove_for_user("user-1", product.id) is True
    assert store.remove_for_user("user-1", product.id) is False

    # Data survives a reload from disk.
    store.save_for_user("user-1", product.id, note="persisted")
    reloaded = SavedProductsStore(str(tmp_path / "saved.json"))
    assert reloaded.list_for_user("user-1")[0].note == "persisted"


def test_vault_store_stores_full_product_snapshot(tmp_path, product):
    store = VaultStore(str(tmp_path / "vault.json"))
    assert store.list_for_user("user-1") == []

    store.save_item("user-1", product, note="live result")
    items = store.list_for_user("user-1")
    assert len(items) == 1
    assert items[0].product.id == product.id
    assert items[0].product.name == product.name

    # Newest item first.
    second = catalog.get_all()[-1]
    store.save_item("user-1", second)
    assert store.list_for_user("user-1")[0].product_id == second.id

    assert store.list_for_user("user-2") == []
    assert store.remove_item("user-1", product.id) is True
    assert store.remove_item("user-1", product.id) is False


def test_history_store_records_recent_first_and_clears(tmp_path):
    store = ViewingHistoryStore(str(tmp_path / "history.json"))

    top_items = [{"id": "p1", "name": "Product", "url": "https://example.com/p1"}]
    for index in range(3):
        store.record_search("user-1", f"query-{index}", top_items)
    store.record_search("user-2", "other-user", top_items)

    entries = store.list_for_user("user-1")
    assert [e.query for e in entries] == ["query-2", "query-1", "query-0"]
    assert entries[0].result_count == len(top_items)
    assert len(store.list_for_user("user-1", limit=2)) == 2

    assert store.clear_for_user("user-1") == 3
    assert store.list_for_user("user-1") == []
    assert len(store.list_for_user("user-2")) == 1
