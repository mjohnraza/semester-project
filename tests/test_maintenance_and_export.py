from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from src.appstore.demand import creation_decision
from src.catalog.maintenance import (
    FreshnessStore,
    check_products,
    extract_price,
    find_stale,
    diff_snapshot,
)
from src.evidence.ledger import EvidenceLedger
from src.recommendation.export import compare_markdown, render_markdown
from src.models.product import DigitalProduct, PricingDetail


def _product(**overrides):
    base = dict(
        id="p1",
        name="Atlas",
        tagline="t",
        category="AI Tools",
        description="d",
        features=["SSO"],
        pricing=PricingDetail(starting_price_usd_monthly=10.0),
        license="Proprietary",
        source_url="https://example.com/atlas",
    )
    base.update(overrides)
    return DigitalProduct(**base)


class _Item:
    def __init__(self):
        self.product = _product()
        self.explanation = "cited claim"
        self.uncertain_claims = ["Snippet-level evidence only"]
        self.evidence_links = ["https://example.com/atlas"]
        self.confidence_level = "Low"


def test_evidence_ledger_records_resolves_and_calibrates(tmp_path):
    ledger = EvidenceLedger(str(tmp_path / "evidence.sqlite3"))
    assert ledger.record_response("t1", [_Item()]) == 1
    pending = ledger.pending()
    assert pending[0]["confidence"] == "Low"

    counts = ledger.resolve_pending(
        lambda url: "Atlas is now on the page", limit=5
    )
    assert counts == {"supported": 1, "conflict": 0, "unreachable": 0}
    assert ledger.calibration()["Low"]["supported"] == 1
    assert ledger.pending() == []


def test_evidence_ledger_marks_dead_sources(tmp_path):
    ledger = EvidenceLedger(str(tmp_path / "evidence.sqlite3"))
    ledger.record_response("t1", [_Item()])

    def fail(url):
        raise RuntimeError("404")

    assert ledger.resolve_pending(fail)["unreachable"] == 1


def test_staleness_and_price_diff(tmp_path):
    old = _product(collected_at=datetime.now(timezone.utc) - timedelta(days=90))
    store = FreshnessStore(str(tmp_path / "catalog.sqlite3"))
    assert find_stale([old], max_age_days=30) == [old]
    assert find_stale([_product()], max_age_days=30) == []

    store.record_check("p1", ok=True, page_hash="old-hash", price=10.0)
    changes = diff_snapshot(old, "Pricing now $19.00 / month", store=store)
    fields = {change.field for change in changes}
    assert "price" in fields
    assert "page_content" in fields
    assert any(change["new_value"] == "19.00" for change in store.changes("p1"))


def test_dead_sources_are_recorded(tmp_path):
    store = FreshnessStore(str(tmp_path / "catalog.sqlite3"))

    def fail(url):
        raise RuntimeError("timeout")

    result = check_products(
        [_product(collected_at=datetime.now(timezone.utc) - timedelta(days=90))],
        fetcher=fail,
        store=store,
        max_age_days=30,
    )
    assert result["checked"] == 0
    assert result["dead"][0]["product_id"] == "p1"
    assert store.last_check("p1")["ok"] == 0


def test_extract_price_handles_common_formats():
    assert extract_price("$12.50 / month") == 12.5
    assert extract_price("€ 9") is None


def test_creation_decision_uses_only_measured_rows():
    assert creation_decision([])["decision"] == "insufficient_evidence"
    promising = creation_decision(
        [{"volume": 60, "difficulty": 30}, {"volume": 50, "difficulty": 40}]
    )
    assert promising["decision"] == "promising"
    assert promising["measured_markets"] == 2
    assert creation_decision([{"volume": 70, "difficulty": 80}])["decision"] == "crowded"
    assert creation_decision([{"volume": 10, "difficulty": 10}])["decision"] == "low_demand"


def _run(trace, items):
    return {
        "trace_id": trace,
        "query": "need a tool",
        "created_at": "2026-01-01",
        "response": {
            "original_query": "need a tool",
            "guardrails": {"engine": "langgraph", "llm_usage": {"total_tokens": 10}},
            "items": [
                {
                    "product": {"id": pid, "name": name, "category": "AI Tools", "source_url": "u"},
                    "score": score,
                    "confidence_level": "High",
                    "explanation": "why",
                    "key_reasons": ["reason"],
                    "cons": ["con"],
                }
                for pid, name, score in items
            ],
        },
    }


def test_markdown_export_and_comparison():
    first = _run("a", [("p1", "Atlas", 90), ("p2", "Bolt", 80)])
    second = _run("b", [("p1", "Atlas", 70), ("p3", "Cedar", 60)])

    memo = render_markdown(first)
    assert "# Recommendation memo" in memo
    assert "Atlas" in memo and "Bolt" in memo
    assert "Tokens: 10" in memo

    comparison = compare_markdown(first, second)
    assert "Shared products" in comparison
    assert "Atlas: 90 vs 70" in comparison
    assert "Only in first run" in comparison and "Bolt" in comparison
    assert "Only in second run" in comparison and "Cedar" in comparison
