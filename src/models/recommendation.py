"""Recommendation and explanation response models."""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from src.models.product import DigitalProduct


class RecommendationItem(BaseModel):
    product: DigitalProduct
    rank: int
    score: float = Field(..., description="Overall composite match score (0-100)")
    semantic_similarity: float = Field(..., description="Retrieval semantic score (0-1)")
    feature_match_score: float = Field(..., description="Feature overlap score (0-1)")
    budget_fit_score: float = Field(..., description="Budget compatibility score (0-1)")
    explanation: str = Field(..., description="Agent-generated grounded explanation")
    pros: List[str] = Field(default_factory=list)
    cons: List[str] = Field(default_factory=list)
    key_reasons: List[str] = Field(default_factory=list)
    evidence_links: List[str] = Field(default_factory=list)
    confidence_level: str = Field(default="High", description="High / Medium / Low")
    uncertain_claims: List[str] = Field(default_factory=list)
    novelty_note: str = Field(default="", description="Short freshness/staleness note for the studio card")
    expected_monthly_cost_usd: Optional[float] = Field(
        default=None, description="Projected monthly spend for the requesting team"
    )
    economic_rank: Optional[int] = Field(
        default=None, description="Rank within the economically-suitable ordering"
    )
    key_reasons_snippet: str = Field(default="", description="Short copy-ready sentence for the card footer")


class RecommendationResponse(BaseModel):
    query_id: str
    original_query: str
    parsed_intent: Dict[str, Any]
    items: List[RecommendationItem]
    retrieval_count: int
    execution_time_ms: float
    model_adapter_used: str = "heuristic-only"
    audit_trace_id: str
    # Cost-control layer diagnostics.
    deterministic: bool = False
    cache_hit: bool = False
    model_tier: str = ""
    model_routing_reason: str = ""
    guardrails: Dict[str, Any] = Field(default_factory=dict)
