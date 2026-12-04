"""Honesty and persistence tests for the reranker improvement loop.

Saved/Vault labels are the only evidence allowed to move a score; app top-1
matches must be reported as weak and excluded. The loop's persistence, dataset
and applied weights are exercised against temporary files.
"""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from src.models.product import DigitalProduct, PricingDetail, ProductCategory
from src.models.query import UserQuery
from src.retrieval import reranker
from src.retrieval.reranker import DEFAULT_WEIGHTS, ProductReranker
from src.tuning import loop


def _product(
    product_id: str,
    name: str,
    price: float,
    *,
    free: bool = True,
    popularity: float = 0.5,
) -> DigitalProduct:
    return DigitalProduct(
        id=product_id,
        name=name,
        tagline=name,
        category=ProductCategory.DEVELOPER_TOOLS,
        description=f"{name} for client reporting",
        features=["client reporting"],
        pricing=PricingDetail(
            starting_price_usd_monthly=price, free_tier_available=free
        ),
        source_url=f"https://example.test/{product_id}",
        popularity_score=popularity,
    )


class _FakeCatalog:
    def __init__(self, products):
        self._products = list(products)

    def get_all(self):
        return list(self._products)


class _FakeHistory:
    def __init__(self, entries):
        self._entries = list(entries)

    def list_for_user(self, user_id, limit=40):
        return self._entries[:limit]


class _FakeSaved:
    def __init__(self, product_ids):
        self._product_ids = list(product_ids)

    def list_for_user(self, user_id):
        return [SimpleNamespace(product_id=pid) for pid in self._product_ids]


class _FakeVault(_FakeSaved):
    pass


def _entry(entry_id: str, query: str, product_ids):
    return SimpleNamespace(
        id=entry_id,
        query=query,
        top_items=[{"id": product_id} for product_id in product_ids],
    )


@pytest.fixture
def products(monkeypatch):
    items = [
        _product("free-one", "Free Reports", 0.0),
        _product("paid-one", "Paid Reports", 40.0, free=False),
        _product("paid-two", "Team Reports", 20.0),
    ]
    monkeypatch.setattr(loop, "catalog", _FakeCatalog(items))
    monkeypatch.setattr(loop, "saved_store", _FakeSaved([]))
    monkeypatch.setattr(loop, "vault_store", _FakeVault([]))
    monkeypatch.setattr(loop, "history_store", _FakeHistory([]))
    monkeypatch.setattr(reranker, "_active_cache", (0.0, None))
    return items


def _patch_paths(monkeypatch, tmp_path):
    monkeypatch.setattr(
        loop.settings, "tuning_dataset_file", str(tmp_path / "dataset.jsonl")
    )
    monkeypatch.setattr(
        loop.settings, "tuning_active_weights_file", str(tmp_path / "weights.json")
    )
    monkeypatch.setattr(
        loop.settings, "tuning_loop_file", str(tmp_path / "runs.json")
    )


def _fresh_state(monkeypatch):
    monkeypatch.setattr(
        loop,
        "_STATE",
        {
            "running": False,
            "stage": "idle",
            "started_at": None,
            "finished_at": None,
            "error": None,
            "last_run": None,
        },
    )


def test_saved_and_vaulted_labels_are_strong_top1_is_weak(products, monkeypatch):
    monkeypatch.setattr(loop, "saved_store", _FakeSaved(["free-one"]))
    monkeypatch.setattr(loop, "vault_store", _FakeVault(["paid-two"]))
    monkeypatch.setattr(
        loop,
        "history_store",
        _FakeHistory(
            [
                _entry("h1", "free client reports", ["free-one", "paid-one"]),
                _entry("h2", "team reporting tool", ["paid-two"]),
                _entry("h3", "paid reporting suite", ["paid-one"]),
            ]
        ),
    )

    examples = {example["history_id"]: example for example in loop.collect_examples()}

    assert examples["h1"]["label_source"] == "saved_or_vaulted"
    assert examples["h1"]["weak"] is False
    assert examples["h1"]["positive_ids"] == ["free-one"]

    assert examples["h2"]["label_source"] == "saved_or_vaulted"
    assert examples["h2"]["weak"] is False

    # Nothing saved or vaulted for this query: the app's top result is weak.
    assert examples["h3"]["label_source"] == "app_top1"
    assert examples["h3"]["weak"] is True
    assert len(loop.strong_examples(list(examples.values()))) == 2
    assert len(loop.weak_examples(list(examples.values()))) == 1


def test_score_excludes_weak_examples(products):
    by_id = {product.id: product for product in products}
    strong = {
        "query": "free client reports",
        "positive_ids": ["free-one"],
        "label_source": "saved_or_vaulted",
        "weak": False,
        "history_id": "h1",
    }
    weak = {
        "query": "paid reporting suite",
        "positive_ids": ["paid-one"],
        "label_source": "app_top1",
        "weak": True,
        "history_id": "h2",
    }

    score = loop._score(DEFAULT_WEIGHTS, [strong, weak], by_id)
    assert score["examples"] == 1
    assert score["weak_excluded"] == 1
    assert score["hit_rate_at_5"] == 1.0

    weak_only = loop._score(DEFAULT_WEIGHTS, [weak], by_id)
    assert weak_only["examples"] == 0
    assert weak_only["weak_excluded"] == 1
    assert weak_only["hit_rate_at_5"] == 0.0
    assert weak_only["ndcg_at_5"] == 0.0


def test_run_loop_refuses_weak_only_history(products, monkeypatch, tmp_path):
    _fresh_state(monkeypatch)
    _patch_paths(monkeypatch, tmp_path)
    monkeypatch.setattr(
        loop,
        "history_store",
        _FakeHistory([_entry("h1", "client reports", ["free-one"])]),
    )

    with pytest.raises(ValueError, match="weak evidence"):
        loop.run_loop(iterations=1, train=False, apply_weights=True)

    assert not (tmp_path / "weights.json").exists()
    assert not (tmp_path / "dataset.jsonl").exists()
    assert not (tmp_path / "runs.json").exists()


def test_saved_weights_are_applied_to_live_reranking(products, monkeypatch, tmp_path):
    weights_file = tmp_path / "weights.json"
    weights_file.write_text(
        json.dumps({"base": 0.0, "price": 1.0, "feature": 0.0, "popularity": 0.0}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        loop.settings, "tuning_active_weights_file", str(weights_file)
    )
    monkeypatch.setattr(reranker, "_active_cache", (0.0, None))

    assert reranker.active_weights() == {
        "base": 0.0,
        "price": 1.0,
        "feature": 0.0,
        "popularity": 0.0,
    }

    cheap = _product("cheap", "Cheap reports", 0.0)
    expensive = _product("expensive", "Cheap reports pro", 80.0, free=False)
    candidates = [(cheap, 0.4), (expensive, 0.8)]
    query = UserQuery(raw_query="cheap reports")

    # Saved weights make price dominate: the free product overtakes the
    # stronger lexical candidate.
    price_ranked = ProductReranker.rerank(candidates, query, top_k=2)
    assert price_ranked[0][0].id == "cheap"

    # Explicit weights win over saved ones and restore the base-score order.
    base_ranked = ProductReranker.rerank(
        candidates,
        query,
        top_k=2,
        weights={"base": 1.0, "price": 0.0, "feature": 0.0, "popularity": 0.0},
    )
    assert base_ranked[0][0].id == "expensive"

    weights_file.unlink()
    monkeypatch.setattr(reranker, "_active_cache", (0.0, None))
    assert reranker.active_weights() is None


def _improving_score(weights, examples, products):
    """Stub where every non-default weight set measurably beats the baseline."""
    tuned = weights != DEFAULT_WEIGHTS
    return {
        "hit_rate_at_5": 1.0 if tuned else 0.5,
        "ndcg_at_5": 0.9 if tuned else 0.4,
        "examples": 1,
        "weak_excluded": 0,
    }


def test_run_loop_persists_run_dataset_and_weights(products, monkeypatch, tmp_path):
    _fresh_state(monkeypatch)
    _patch_paths(monkeypatch, tmp_path)
    monkeypatch.setattr(loop, "saved_store", _FakeSaved(["paid-one"]))
    monkeypatch.setattr(
        loop,
        "history_store",
        _FakeHistory([_entry("h1", "paid client reporting tool", ["paid-one"])]),
    )
    monkeypatch.setattr(loop, "_score", _improving_score)

    run = loop.run_loop(iterations=2, train=False, apply_weights=True)

    assert run["status"] == "completed"
    assert run["improved"] is True
    assert run["weights_applied"] is True
    assert run["weights_kept"] == "tuned"
    assert run["best_weights"] != DEFAULT_WEIGHTS
    assert run["best"]["examples"] == 1
    assert run["weak_examples"] == 0
    assert run["iterations_run"] >= 1
    assert run["iterations_run"] <= 2
    assert run["training"]["status"] == "skipped"

    dataset_lines = [
        line
        for line in (tmp_path / "dataset.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert len(dataset_lines) == 1
    assert "paid-one" in json.loads(dataset_lines[0])["output"]

    persisted = json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))
    assert persisted[-1]["status"] == "completed"
    assert persisted[-1]["best_weights"] == run["best_weights"]
    assert json.loads((tmp_path / "weights.json").read_text(encoding="utf-8")) == run[
        "best_weights"
    ]

    assert loop.loop_history()[0]["status"] == "completed"


def test_no_improvement_keeps_default_weights(products, monkeypatch, tmp_path):
    _fresh_state(monkeypatch)
    _patch_paths(monkeypatch, tmp_path)
    monkeypatch.setattr(loop, "saved_store", _FakeSaved(["paid-one"]))
    monkeypatch.setattr(
        loop,
        "history_store",
        _FakeHistory([_entry("h1", "paid client reporting tool", ["paid-one"])]),
    )

    def flat_score(weights, examples, products):
        return {
            "hit_rate_at_5": 1.0,
            "ndcg_at_5": 1.0,
            "examples": 1,
            "weak_excluded": 0,
        }

    monkeypatch.setattr(loop, "_score", flat_score)

    run = loop.run_loop(iterations=2, train=False, apply_weights=True)

    assert run["improved"] is False
    assert run["weights_applied"] is False
    assert run["weights_kept"] == "default"
    # Nothing is applied, so the reranker keeps showing the default weights.
    assert not (tmp_path / "weights.json").exists()
    # The dataset is still persisted for later training.
    assert (tmp_path / "dataset.jsonl").exists()
    persisted = json.loads((tmp_path / "runs.json").read_text(encoding="utf-8"))
    assert persisted[-1]["improved"] is False
    assert persisted[-1]["weights_applied"] is False
