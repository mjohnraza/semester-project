"""Print one end-to-end recommendation with provenance and verification methods.

Runs the real agent workflow against the local seed catalog, with web search
and live re-fetching disabled by the caller, so the output is reproducible
offline. The printed fields are the ones the README's audit example uses.
"""
import asyncio
import json

from src.agents.orchestrator import AgenticWorkflowOrchestrator
from src.models.query import UserQuery

QUERY = "open source vector database with metadata filtering under $50"


async def main() -> None:
    workflow = AgenticWorkflowOrchestrator()
    response = await workflow.run_workflow(
        UserQuery(
            raw_query=QUERY,
            max_monthly_budget=50.0,
            must_have_open_source=True,
            top_k=3,
        )
    )
    payload = {
        "query": response.original_query,
        "retrieval_count": response.retrieval_count,
        "model_adapter_used": response.model_adapter_used,
        "deterministic": response.deterministic,
        "items": [
            {
                "rank": item.rank,
                "product": item.product.name,
                "score": item.score,
                "pricing": {
                    "model": item.product.pricing.model.value,
                    "starting_price_usd_monthly": item.product.pricing.starting_price_usd_monthly,
                },
                "source_url": item.product.source_url,
                "evidence_links": item.evidence_links,
                "verification_methods": item.product.metadata.get("verification_methods", []),
                "confidence_level": item.confidence_level,
                "uncertain_claims": item.uncertain_claims,
                "novelty_note": item.novelty_note,
            }
            for item in response.items
        ],
    }
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
