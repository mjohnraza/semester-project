"""Tests for FastAPI endpoints and MCP server."""
import pytest
from fastapi.testclient import TestClient
from src.api.app import app
from src.mcp.server import mcp_server

client = TestClient(app)


def test_health_endpoint():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "healthy"
    assert data["catalog_size"] > 0


def test_products_endpoint():
    resp = client.get("/api/products")
    assert resp.status_code == 200
    products = resp.json()
    assert len(products) > 0


def test_recommend_endpoint():
    payload = {
        "raw_query": "Need an open-source vector database for Python with metadata filtering",
        "top_k": 3,
    }
    resp = client.post("/api/recommend", json=payload)
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data
    assert len(data["items"]) > 0
    assert data["items"][0]["score"] > 0


def test_evaluate_endpoint():
    resp = client.get("/api/evaluate")
    assert resp.status_code == 200
    data = resp.json()
    assert "fine_tuned_lora_rag" in data
    assert "improvement_ndcg_pct" in data


def test_audit_endpoint():
    # The audit trail is private: anonymous and under-scoped callers are rejected.
    assert client.get("/api/audit").status_code == 401

    tokens = client.post(
        "/api/auth/oauth/token",
        json={
            "grant_type": "password",
            "username": "analyst@recommender.local",
            "password": "AnalystPass!2026",
        },
    ).json()
    resp = client.get("/api/audit", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert resp.status_code == 200
    data = resp.json()
    assert "events" in data
    # Non-admin callers only see events carrying their own user_id.
    for event in data["events"]:
        assert event["payload"].get("user_id") == tokens["user"]["id"]


@pytest.mark.asyncio
async def test_mcp_server_tools():
    tools = mcp_server.list_tools()
    assert len(tools) >= 5
    tool_names = [t["name"] for t in tools]
    assert "search_products" in tool_names
    assert "verify_product_claims" in tool_names

    # Test call_tool search
    res = await mcp_server.call_tool("search_products", {"query": "vector database", "top_k": 2})
    assert "results" in res
    assert len(res["results"]) > 0

    # Test call_tool verify
    verif = await mcp_server.call_tool(
        "verify_product_claims",
        {"product_id": "qdrant-vector-db", "claimed_features": ["HNSW Vector Indexing", "NonExistentMagicFeature"]},
    )
    assert verif["product_id"] == "qdrant-vector-db"
    assert "HNSW Vector Indexing" in verif["matched_features"]
    assert "NonExistentMagicFeature" in verif["unverified_features"]
