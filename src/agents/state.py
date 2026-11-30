"""Workflow state for multi-agent pipeline."""
from typing import Any, Dict, List, Optional, Tuple
from pydantic import BaseModel, ConfigDict, Field
from src.models.product import DigitalProduct
from src.models.query import UserQuery
from src.models.recommendation import RecommendationItem


class AgentState(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    trace_id: str
    query: UserQuery
    parsed_intent: Dict[str, Any] = Field(default_factory=dict)
    crawled_evidence: List[Dict[str, Any]] = Field(default_factory=list)
    # Server-side URL fetches are only allowed for authenticated callers.
    url_fetch_allowed: bool = False
    retrieved_candidates: List[Tuple[DigitalProduct, float]] = Field(default_factory=list)
    ranked_items: List[RecommendationItem] = Field(default_factory=list)
    verification_passed: bool = True
    audit_notes: List[str] = Field(default_factory=list)
    model_adapter_used: str = "heuristic-only"
    execution_time_ms: float = 0.0
    # Cost-control layer state.
    deterministic_path: bool = False
    deterministic_reason: str = ""
    model_tier: str = ""
    model_routing_reason: str = ""
    context_summary: Dict[str, Any] = Field(default_factory=dict)
    guardrail_notes: List[str] = Field(default_factory=list)
    llm_usage: Dict[str, int] = Field(default_factory=dict)
    cache_hit: bool = False
