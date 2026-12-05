"""Query and user constraint models."""
from typing import List, Literal, Optional
from pydantic import BaseModel, Field
from src.models.product import ProductCategory, PricingModel


class UserQuery(BaseModel):
    raw_query: str = Field(..., description="Natural language prompt of requirements")
    category: Optional[ProductCategory] = None
    max_monthly_budget: Optional[float] = None
    preferred_pricing: Optional[List[PricingModel]] = None
    required_features: List[str] = Field(default_factory=list)
    preferred_tech_stack: List[str] = Field(default_factory=list)
    must_have_open_source: bool = False
    include_web_search: bool = True
    # Which ranker to use: "auto" keeps the cost-aware router, "deterministic"
    # never invokes the model, "lora" insists on the adapter (and says so when
    # it is unreachable instead of silently falling back).
    ranker: Literal["auto", "deterministic", "lora"] = Field(
        default="auto", description="auto | deterministic | lora"
    )
    # Selected Puter.js model for AI reranking (e.g. "gpt-5.4-nano", "claude-sonnet-5-5").
    # When set, overrides the default puter_model in settings.
    puter_model: Optional[str] = Field(
        default=None, description="Puter.js model ID for AI reranking"
    )
    top_k: int = Field(default=5, ge=1, le=20)
    # Projected team size for seat-based products (default 1 = solo engineer).
    team_size: int = Field(default=1, ge=1)
    # Projected monthly usage (e.g. vector queries, API calls). Default 0.
    monthly_requests: int = Field(default=0, ge=0)

    # When True, the economic re-ranker prefers the cheapest projected cost
    # subject to every hard constraint passing.
    most_economical: bool = Field(default=False, description="Prefer lowest projected monthly cost, not the cheapest advertised plan")

    # When True, the recommendation engine also computes a Pareto decision
    # studio: four decision profiles across price, evidence, openness and
    # feature coverage, so the user sees trade-offs rather than one opaque
    # answer.
    pareto_studio: bool = Field(default=True, description="Compute a Pareto decision studio of four trade-off profiles")