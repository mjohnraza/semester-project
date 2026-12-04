"""Tests for Confident AI DeepEval integration."""
from __future__ import annotations

import pytest
from deepeval.test_case import LLMTestCase
from fastapi.testclient import TestClient

from src.api.app import app
from src.evaluation.deepeval_suite import (
    CatalogFaithfulnessMetric,
    ConstraintComplianceMetric,
    ContextPrecisionProxyMetric,
    ProductRelevanceMetric,
    VLLMDeepevalLLM,
    run_deepeval_suite,
)

client = TestClient(app)


def test_deepeval_custom_metrics_on_llm_test_case():
    test_case = LLMTestCase(
        input="open-source vector database for Python with zero budget",
        actual_output="1. Qdrant (qdrant-vector-db) — Vector Databases, Open Source (Free / Open). Fast vector search for Python.",
        expected_output="qdrant-vector-db",
        retrieval_context=[
            "ID: qdrant-vector-db | Name: Qdrant | Category: Vector Databases | "
            "Pricing: Open Source (free/open, free_tier=True) | License: Apache-2.0 | "
            "Tagline: High-performance vector database for Python | "
            "Features: HNSW Vector Indexing, Metadata Filtering, Python SDK"
        ],
        metadata={"constraints": {"category": "Vector Databases", "must_open_source": True, "max_budget": 0.0}},
    )

    faith = CatalogFaithfulnessMetric(threshold=0.5)
    rel = ProductRelevanceMetric(threshold=0.5)
    prec = ContextPrecisionProxyMetric(threshold=0.5)
    cons = ConstraintComplianceMetric(threshold=0.7)

    assert faith.measure(test_case) >= 0.5 and faith.is_successful()
    assert rel.measure(test_case) >= 0.5 and rel.is_successful()
    assert prec.measure(test_case) == 1.0 and prec.is_successful()
    assert cons.measure(test_case) == 1.0 and cons.is_successful()


def test_vllm_deepeval_llm_interface():
    llm = VLLMDeepevalLLM(base_url="http://127.0.0.1:8001/v1", model="test-lora")
    assert llm.get_model_name() == "vllm:test-lora"
    assert llm.load_model() == "http://127.0.0.1:8001/v1"


@pytest.mark.asyncio
async def test_run_deepeval_suite_deterministic():
    report = await run_deepeval_suite(judge_mode="deterministic", threshold=0.5)
    assert report.total_cases == 4
    assert report.judge_mode == "deterministic"
    assert report.deepeval_version
    assert "Catalog Faithfulness" in report.metric_averages
    assert "Answer Relevancy" in report.metric_averages
    assert "Contextual Precision" in report.metric_averages
    assert "Constraint Compliance" in report.metric_averages


def test_deepeval_api_endpoints():
    resp = client.get("/api/evaluate/deepeval?judge_mode=deterministic&threshold=0.5")
    assert resp.status_code == 200
    data = resp.json()
    assert data["total_cases"] == 4
    assert len(data["test_cases"]) == 4

    custom_resp = client.post(
        "/api/evaluate/deepeval/case",
        json={
            "input": "open-source observability tracing tool",
            "actual_output": "OpenTelemetry provides open-source distributed tracing and telemetry collection.",
            "expected_output": "opentelemetry-standard",
            "retrieval_context": [
                "ID: opentelemetry-standard | Name: OpenTelemetry | Category: Developer Tools | "
                "Pricing: Open Source (free/open, free_tier=True) | "
                "Description: Open-source distributed tracing and observability framework."
            ],
            "constraints": {"must_open_source": True},
            "judge_mode": "deterministic",
            "threshold": 0.5,
        },
    )
    assert custom_resp.status_code == 200
    custom_data = custom_resp.json()
    assert custom_data["total_cases"] == 1
    assert custom_data["passed_cases"] == 1


def test_observability_summary_endpoint():
    resp = client.get("/api/observability/summary")
    assert resp.status_code == 200
    data = resp.json()
    assert data["deepeval"]["enabled"] is True
    assert "caches" in data
    assert "tool_guard" in data
    assert "audit_stats" in data
