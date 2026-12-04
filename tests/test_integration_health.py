"""Integration health must reflect real hook outcomes, not optimistic defaults."""
from __future__ import annotations

import pytest

from src.integrations import hooks, registry


@pytest.fixture
def fake_catalog(monkeypatch):
    monkeypatch.setattr(
        registry,
        "integration_catalog",
        lambda: [
            {
                "id": "alpha",
                "name": "Alpha",
                "configured": True,
                "note": "Alpha is configured.",
            },
            {
                "id": "beta",
                "name": "Beta",
                "configured": False,
                "note": "Set BETA_KEY to enable Beta.",
            },
        ],
    )
    monkeypatch.setattr(hooks, "_STATE", {})
    return hooks


def _by_id(health):
    return {item["id"]: item for item in health}


def test_unconfigured_is_idle_and_configured_is_configured(fake_catalog):
    health = _by_id(fake_catalog.integration_health())

    assert health["alpha"]["state"] == "configured"
    assert health["alpha"]["configured"] is True
    assert health["alpha"]["events"] == 0
    assert health["alpha"]["last_ok"] is None

    assert health["beta"]["state"] == "idle"
    assert health["beta"]["configured"] is False
    assert health["beta"]["detail"] == "Set BETA_KEY to enable Beta."


def test_failed_hook_marks_failing_then_recovers(fake_catalog):
    fake_catalog.record_event("alpha", False, "Mirror rejected HTTP 404")

    failing = _by_id(fake_catalog.integration_health())["alpha"]
    assert failing["state"] == "failing"
    assert failing["last_ok"] is False
    assert failing["events"] == 1
    assert "404" in failing["last_detail"]
    assert failing["last_event_at"]

    fake_catalog.record_event("alpha", True, "Profile mirrored.")
    recovered = _by_id(fake_catalog.integration_health())["alpha"]
    assert recovered["state"] == "configured"
    assert recovered["last_ok"] is True
    assert recovered["events"] == 2
    assert recovered["detail"] == "Profile mirrored."


def test_consecutive_failures_are_counted(fake_catalog):
    fake_catalog.record_event("alpha", False, "first")
    fake_catalog.record_event("alpha", False, "second")

    alpha = _by_id(fake_catalog.integration_health())["alpha"]
    assert alpha["state"] == "failing"
    assert alpha["events"] == 2
    assert alpha["last_detail"] == "second"


def test_failed_outcome_on_unconfigured_integration_stays_idle(fake_catalog):
    # A hook can only run when configured; if configuration is later removed the
    # integration must read as idle rather than failing on a stale outcome.
    fake_catalog.record_event("beta", False, "stale failure")

    beta = _by_id(fake_catalog.integration_health())["beta"]
    assert beta["state"] == "idle"
    assert beta["last_ok"] is False
    assert beta["events"] == 1
