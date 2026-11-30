"""Measure the LangGraph workflow on the project's fixture benchmark.

Compares against ``benchmarks/baseline_workflow.json`` (captured before the
LangGraph/PydanticAI integration) and writes the measured results to
``benchmarks/langgraph_workflow.json``. No numbers are estimated: metrics come
from ``RecommendationEvaluator`` helpers, latency is wall-clock, and model
usage is whatever the run actually reported.

Run:
    python scripts/benchmark_workflow.py
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

from src.agents.orchestrator import AgenticWorkflowOrchestrator
from src.lora.evaluation import RecommendationEvaluator, _satisfies_constraints
from src.optimization.cache import clear_pipeline_caches

BENCHMARKS = Path("benchmarks")


async def measure() -> dict:
    workflow = AgenticWorkflowOrchestrator()
    evaluator = RecommendationEvaluator
    rows = []

    for query in evaluator.BENCHMARK_QUERIES:
        user_query = evaluator._query_from(query)
        clear_pipeline_caches()
        started = time.perf_counter()
        response = await workflow.run_workflow(user_query)
        latency_ms = (time.perf_counter() - started) * 1000.0
        ids = [item.product.id for item in response.items]
        rows.append(
            {
                "query_id": query.query_id,
                "ids": ids,
                "ndcg_at_5": evaluator.calculate_ndcg(ids, query.expected_top_ids, 5),
                "mrr": evaluator.calculate_mrr(ids, query.expected_top_ids),
                "precision_at_1": evaluator.calculate_precision_at_k(
                    ids, query.expected_top_ids, 1
                ),
                "precision_at_3": evaluator.calculate_precision_at_k(
                    ids, query.expected_top_ids, 3
                ),
                "precision_at_5": evaluator.calculate_precision_at_k(
                    ids, query.expected_top_ids, 5
                ),
                "constraint_satisfaction": (
                    sum(
                        1
                        for item in response.items
                        if _satisfies_constraints(item.product, user_query)
                    )
                    / len(response.items)
                    if response.items
                    else 0.0
                ),
                "latency_ms": round(latency_ms, 2),
                "verification_attempts": response.guardrails.get("verification_attempts", 0),
                "stage_failures": sum(
                    1
                    for trace in response.guardrails.get("stage_trace", [])
                    if trace.get("status") == "error"
                ),
                "engine": response.guardrails.get("engine"),
                "model_adapter_used": response.model_adapter_used,
            }
        )

    count = len(rows)
    return {
        "label": "langgraph_workflow",
        "captured_at": "2026-11-30",
        "queries": rows,
        "aggregate": {
            "ndcg_at_5": round(sum(row["ndcg_at_5"] for row in rows) / count, 4),
            "mrr": round(sum(row["mrr"] for row in rows) / count, 4),
            "precision_at_1": round(sum(row["precision_at_1"] for row in rows) / count, 4),
            "precision_at_3": round(sum(row["precision_at_3"] for row in rows) / count, 4),
            "precision_at_5": round(sum(row["precision_at_5"] for row in rows) / count, 4),
            "constraint_satisfaction": round(
                sum(row["constraint_satisfaction"] for row in rows) / count, 4
            ),
            "avg_latency_ms": round(sum(row["latency_ms"] for row in rows) / count, 2),
            "verification_attempts_total": sum(
                row["verification_attempts"] for row in rows
            ),
            "agent_execution_failures": sum(row["stage_failures"] for row in rows),
        },
    }


def main() -> None:
    BENCHMARKS.mkdir(exist_ok=True)
    measured = asyncio.run(measure())
    (BENCHMARKS / "langgraph_workflow.json").write_text(
        json.dumps(measured, indent=2), encoding="utf-8"
    )

    baseline_path = BENCHMARKS / "baseline_workflow.json"
    if baseline_path.exists():
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))["aggregate"]
        print(f"{'metric':<26}{'baseline':>10}{'langgraph':>12}")
        for key in (
            "ndcg_at_5",
            "mrr",
            "precision_at_5",
            "constraint_satisfaction",
            "avg_latency_ms",
        ):
            print(f"{key:<26}{baseline.get(key, ''):>10}{measured['aggregate'][key]:>12}")
    print(json.dumps(measured["queries"], indent=2))


if __name__ == "__main__":
    main()
