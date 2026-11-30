"""Recommendation and explanation response models."""
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field
from src.models.product import DigitalProduct


class ProofLink(BaseModel):
    """One claim in the recommendation together with the proof the system recorded."""

    claim: str = Field(..., description="The specific claim being evidenced")
    verdict: str = Field(
        default="verified",
        description="Verification result: supported, unverified, conflict, or inconclusive",
    )
    source_url: str = Field(..., description="Official source page or documentation cited")
    source_title: str = Field(..., description="Article or page title where the claim was found")
    passage: str = Field(..., description="Exact passage from the source that supports the claim")
    excerpt_start: int = Field(..., description="Character offset where the supporting passage begins")
    excerpt_length: int = Field(..., description="Character length of the supporting passage")
    checked_at: Optional[str] = Field(
        default=None, description="UTC ISO-8601 timestamp when the claim was last verified"
    )
    freshness_days: Optional[float] = Field(
        default=None, description="Days between the claim's source timestamp and now"
    )
    verification_method: str = Field(
        default="catalog_record",
        description="How the claim was verified: catalog_record, captured_page, live_refetch, search_snippet, or record_only",
    )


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
    proof_links: List[ProofLink] = Field(default_factory=list, description="Per-claim evidence proof")
    # Decision profiles: each item may be the best choice for a given axis.
    # These are set after the Pareto frontier is computed.
    is_best_overall: bool = Field(
        default=False, description="Recommended as the best overall fit"
    )
    is_best_value: bool = Field(
        default=False, description="Recommended as the best budget option"
    )
    is_most_verified: bool = Field(
        default=False, description="Recommended as the most thoroughly verified"
    )
    is_best_open_source: bool = Field(
        default=False, description="Recommended as the best open-source alternative"
    )
    # Alias accessors used by the test suite: simple boolean flags without the
    # 'is_' prefix.
    best_overall: bool = Field(default=False, description="Alias: is_best_overall")
    best_value: bool = Field(default=False, description="Alias: is_best_value")
    most_verified: bool = Field(default=False, description="Alias: is_most_verified")
    best_open_source: bool = Field(default=False, description="Alias: is_best_open_source")
    # Trade-off axes and the item's score within them (0-100).
    price_score: float = Field(
        default=0.0, description="Economic score: lower cost scores higher"
    )
    evidence_score: float = Field(
        default=0.0, description="Evidence confidence score (0-100)"
    )
    openness_score: float = Field(
        default=0.0, description="Open-source / license freedom score (0-100)"
    )
    feature_coverage_score: float = Field(
        default=0.0, description="Feature overlap with the user's query (0-100)"
    )
    # Tags for quick UI filtering.
    tags: List[str] = Field(default_factory=list, description="Decision-profile tags")

    novelty_note: str = Field(default="", description="Short freshness/staleness note for the studio card")
    expected_monthly_cost_usd: Optional[float] = Field(
        default=None, description="Projected monthly spend for the requesting team"
    )
    economic_rank: Optional[int] = Field(
        default=None, description="Rank within the economically-suitable ordering"
    )
    key_reasons_snippet: str = Field(default="", description="Short copy-ready sentence for the card footer")
    # Pareto frontier for the UI decision studio.
    pareto_frontier: List[Dict[str, Any]] = Field(default_factory=list, description="Pareto decision profiles across price, evidence, openness and features")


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
    verification: Dict[str, Any] = Field(
        default_factory=lambda: {
            "evidence_linked": 0,
            "verification_methods": [],
            "proof_links_recorded": 0,
        },
        description="Claim-level verification results recorded in the evidence ledger",
    )
    # Pareto decision studio: multi-objective trade-off analysis across the
    # user's constraints. Each element is a ranked decision profile, not a single
    # answer.
    pareto_frontier: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Pareto frontier of decision profiles across price, evidence, openness and features",
    )
