"""Chat agent runs must trace approvals, declines and failures honestly."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from src.api.app import app

client = TestClient(app)

CHAIN_STEPS = [
    {"id": "radar", "tool": "@radar", "label": "Market radar", "status": "awaiting_approval"},
    {"id": "draft", "tool": "@draft", "label": "Draft product", "status": "pending"},
    {"id": "vault", "tool": "@vault", "label": "Saved Vault", "status": "pending"},
]


def _create_chain():
    response = client.post(
        "/api/agent-runs",
        json={
            "title": "Product chain · freelance invoicing",
            "prompt": "I want to create a digital product for freelance designers",
            "kind": "chain",
            "steps": CHAIN_STEPS,
        },
    )
    assert response.status_code == 200
    return response.json()["run"]


def test_chain_run_records_each_approval_and_decline():
    run = _create_chain()

    assert run["id"].startswith("run_")
    assert run["status"] == "running"
    assert len(run["steps"]) == 3

    approved = client.patch(
        f"/api/agent-runs/{run['id']}/steps/radar",
        json={"status": "completed", "detail": "Top opportunity: habit tracker"},
    )
    assert approved.status_code == 200
    assert approved.json()["run"]["steps"][0]["status"] == "completed"
    assert approved.json()["run"]["status"] == "running"

    declined = client.patch(
        f"/api/agent-runs/{run['id']}/steps/draft",
        json={"status": "declined", "detail": "Declined by the user"},
    )
    assert declined.status_code == 200
    assert declined.json()["run"]["steps"][1]["status"] == "declined"

    last = client.patch(
        f"/api/agent-runs/{run['id']}/steps/vault",
        json={"status": "declined", "detail": "Not run"},
    )
    assert last.status_code == 200
    assert last.json()["run"]["status"] == "completed"

    listed = client.get("/api/agent-runs?limit=10")
    assert listed.status_code == 200
    assert any(item["id"] == run["id"] for item in listed.json()["items"])


def test_failed_step_marks_the_run_as_attention_not_success():
    run = _create_chain()

    response = client.patch(
        f"/api/agent-runs/{run['id']}/steps/radar",
        json={"status": "failed", "detail": "Radar could not reach the storefronts"},
    )
    assert response.status_code == 200
    assert response.json()["run"]["status"] == "attention"


def test_customer_draft_run_traces_research_review_and_save():
    response = client.post(
        "/api/agent-runs",
        json={
            "title": "Customer profile · freelance designers",
            "prompt": "Make a customer profile for freelance designers who hate invoicing",
            "kind": "customer",
            "steps": [
                {"id": "research", "tool": "@customer", "label": "Web research", "status": "running"},
                {"id": "review", "tool": "@customer", "label": "Human review", "status": "awaiting_approval"},
                {"id": "save", "tool": "@customer", "label": "Save profile", "status": "pending"},
            ],
        },
    )
    assert response.status_code == 200
    run = response.json()["run"]
    assert run["kind"] == "customer"

    client.patch(
        f"/api/agent-runs/{run['id']}/steps/research",
        json={"status": "completed", "detail": "Found 3 live web results."},
    )
    client.patch(
        f"/api/agent-runs/{run['id']}/steps/review",
        json={"status": "declined", "detail": "Declined by the user"},
    )
    final = client.patch(
        f"/api/agent-runs/{run['id']}/steps/save",
        json={"status": "declined", "detail": "Not run."},
    )
    assert final.status_code == 200
    assert final.json()["run"]["status"] == "completed"


@pytest.mark.parametrize("status", ["running", "completed", "declined", "failed"])
def test_run_status_can_be_updated_directly(status):
    run = _create_chain()
    response = client.patch(
        f"/api/agent-runs/{run['id']}",
        json={"status": status, "detail": "manual close"},
    )
    assert response.status_code == 200
    assert response.json()["run"]["status"] == status


def test_closed_run_ignores_late_step_updates():
    """Closing a chain or artifact is final; a slow tool reply cannot reopen it."""
    run = _create_chain()
    closed = client.patch(
        f"/api/agent-runs/{run['id']}",
        json={"status": "declined", "detail": "Chain closed before every step was resolved."},
    )
    assert closed.status_code == 200
    assert closed.json()["run"]["status"] == "declined"

    late = client.patch(
        f"/api/agent-runs/{run['id']}/steps/radar",
        json={"status": "completed", "detail": "late radar reply"},
    )
    assert late.status_code == 200
    assert late.json()["run"]["status"] == "declined"
    assert late.json()["run"]["steps"][0]["status"] == "awaiting_approval"
    assert late.json()["run"]["steps"][0]["detail"] is None


@pytest.mark.parametrize("late_status", ["running", "completed", "attention"])
def test_closed_run_cannot_be_reopened(late_status):
    run = _create_chain()
    client.patch(
        f"/api/agent-runs/{run['id']}",
        json={"status": "declined", "detail": "Artifact closed before a decision was made."},
    )

    reopened = client.patch(
        f"/api/agent-runs/{run['id']}",
        json={"status": late_status, "detail": "late reply"},
    )
    assert reopened.status_code == 200
    assert reopened.json()["run"]["status"] == "declined"
    assert reopened.json()["run"]["ended_at"] is not None
    assert reopened.json()["run"]["detail"] == "Artifact closed before a decision was made."


def test_unknown_run_returns_404():
    assert client.patch("/api/agent-runs/run_missing", json={"status": "completed"}).status_code == 404
    assert client.get("/api/agent-runs/run_missing").status_code == 404
