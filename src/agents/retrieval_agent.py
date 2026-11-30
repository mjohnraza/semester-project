"""Retrieval Agent integrating Hybrid BM25 and Semantic Vector search."""
import logging
from typing import Any, Dict, List, Optional

from src.agents.base import BaseAgent
from src.agents.state import AgentState
from src.models.product import DigitalProduct
from src.retrieval.hybrid_retriever import HybridRetriever
from src.telemetry.otel_audit import trace_agent_execution

logger = logging.getLogger(__name__)


def _coerce_product(value: Any) -> Optional[DigitalProduct]:
    """Rehydrate a product that crossed a serialized graph boundary.

    LangGraph validation turns the evidence payloads into dictionaries, so an
    ``isinstance`` check alone silently discards every live web candidate.
    """
    if isinstance(value, DigitalProduct):
        return value
    if isinstance(value, dict):
        try:
            return DigitalProduct.model_validate(value)
        except Exception:  # noqa: BLE001 - malformed evidence must not fail retrieval
            return None
    return None


class RetrievalAgent(BaseAgent):
    """Executes hybrid retrieval over the indexed catalog and live web discoveries."""

    def __init__(self, hybrid_retriever: HybridRetriever):
        super().__init__(name="RetrievalAgent", role="Hybrid RAG search and candidate scoring")
        self.retriever = hybrid_retriever

    @trace_agent_execution(agent_name="RetrievalAgent", event_type="execute_retrieval")
    async def process(self, state: AgentState) -> AgentState:
        live_products: List[DigitalProduct] = []
        for evidence in state.crawled_evidence:
            if not isinstance(evidence, dict):
                continue
            product = _coerce_product(evidence.get("product"))
            if product is not None:
                live_products.append(product)

        if live_products:
            # Score live web discoveries alongside verified catalog products
            combined = live_products + list(self.retriever.products)
            dynamic_retriever = HybridRetriever(products=combined)
            candidates = await dynamic_retriever.retrieve(state.query, candidate_pool_size=20)
        else:
            candidates = await self.retriever.retrieve(state.query, candidate_pool_size=15)

        state.retrieved_candidates = candidates
        state.audit_notes.append(
            f"RetrievalAgent retrieved {len(candidates)} candidates ({len(live_products)} from live web)."
        )
        return state
