"""Run the offline evaluation harness against the LangGraph workflow.

    python scripts/evaluate.py --run --limit 40 --out benchmarks/eval_report.json

By default this only validates the dataset. ``--run`` invokes the real workflow
for each query, so a reachable provider and its latency/cost apply.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.data.loader import catalog  # noqa: E402
from src.evaluation.harness import evaluate, load_queries  # noqa: E402

DATASET = "data/evaluation/queries.jsonl"


def _retrieval_arm(query: str):
    from src.models.query import UserQuery
    from src.retrieval.hybrid_retriever import HybridRetriever

    retriever = HybridRetriever()
    result = retriever.search(UserQuery(raw_query=query))
    return [getattr(item, "id", item[0].id if isinstance(item, tuple) else None) for item in result]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset", default=DATASET)
    parser.add_argument("--run", action="store_true", help="execute the workflow")
    parser.add_argument("--limit", type=int, default=40)
    parser.add_argument("--out", default="benchmarks/eval_report.json")
    args = parser.parse_args()

    queries = load_queries(args.dataset)[: max(1, args.limit)]
    products = {product.id: product for product in catalog.get_all()}
    print(
        f"loaded {len(queries)} queries; label sources: "
        f"{sorted({q.label_source for q in queries})}"
    )
    if not args.run:
        print("validation only; pass --run to execute the workflow")
        return

    from src.agents.orchestrator import AgenticWorkflowOrchestrator
    from src.models.query import UserQuery

    orchestrator = AgenticWorkflowOrchestrator()

    async def langgraph_arm(query: str):
        response = await orchestrator.run_workflow(UserQuery(raw_query=query))
        return [item.product.id for item in response.items]

    async def main_eval():
        return await evaluate(
            {"langgraph": langgraph_arm},
            queries,
            products=products,
        )

    report = asyncio.run(main_eval())
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report["arms"]["langgraph"], indent=2, default=str)[:4000])
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
