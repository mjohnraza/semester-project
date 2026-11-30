"""Product schemas and data structures."""

from datetime import datetime, timezone

from enum import Enum

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field





class ProductCategory(str, Enum):

    AI_TOOLS = "AI Tools"

    SAAS_PLATFORMS = "SaaS Platforms"

    DEVELOPER_TOOLS = "Developer Tools"

    APIS = "APIs"

    ONLINE_COURSES = "Online Courses"

    DIGITAL_RESOURCES = "Digital Resources"

    VECTOR_DATABASES = "Vector Databases"





class PricingModel(str, Enum):

    FREE = "Free"

    FREEMIUM = "Freemium"

    PAID = "Paid"

    OPEN_SOURCE = "Open Source"

    CONTACT_SALES = "Contact Sales"





class PricingModel(str, Enum):
    FREE = "Free"
    FREEMIUM = "Freemium"
    PAID = "Paid"
    OPEN_SOURCE = "Open Source"
    CONTACT_SALES = "Contact Sales"


class PricingDetail(BaseModel):
    """Price anchor plus a projected monthly cost surface for the most common teams.

    ``starting_price_usd_monthly`` is the cheapest advertised plan.
    ``expected_monthly_cost_usd`` projects the monthly bill for the search team
    (users * per-seat tresh + requests * per-query tier + overage) at zero usage.
    """
    model: PricingModel = PricingModel.FREEMIUM
    starting_price_usd_monthly: Optional[float] = 0.0
    free_tier_available: bool = True
    details: Optional[str] = None
    # Seat-based touch points (e.g. dashboards, admin consoles). None means
    # the product is not priced by seat.
    seat_price_usd_monthly: Optional[float] = None
    seats_included: Optional[int] = None
    # Usage touch points (e.g. vector queries, API calls, computed units).
    # None means the product is not priced by monthly usage.
    usage_price_usd_per_1k: Optional[float] = None
    requests_included: Optional[int] = None
    requests_tier: Optional[str] = None
    # Overages above the included allowance are billed in the same unit as the
    # usage tier, or None/0 when overage is not modeled.
    overage_price_usd_per_1k: Optional[float] = None
    overage_enabled: bool = True
    # Projected monthly cost for the requester's team at zero usage.
    # See compute_expected_cost() for the formula.
    expected_monthly_cost_usd: Optional[float] = None






class ProductReview(BaseModel):

    """Individual user or engineering review for a digital product."""

    author: str

    role: Optional[str] = None

    rating: float = Field(ge=1.0, le=5.0)

    comment: str

    source: Optional[str] = None

    date: Optional[str] = None





class ProductTestimonial(BaseModel):

    """Customer or team testimonial endorsing a digital product."""

    quote: str

    author: str

    title: Optional[str] = None

    company: Optional[str] = None

    source: Optional[str] = None





class RatingSummary(BaseModel):

    """Aggregated rating metadata when available."""

    average_rating: float = Field(ge=0.0, le=5.0)

    review_count: int = Field(ge=0)

    source: Optional[str] = None





class DigitalProduct(BaseModel):

    id: str = Field(..., description="Unique product identifier slug")

    name: str = Field(..., description="Product name")

    tagline: str = Field(..., description="Short marketing punchline")

    category: ProductCategory

    description: str

    features: List[str] = Field(default_factory=list)

    pricing: PricingDetail = Field(default_factory=PricingDetail)

    license: Optional[str] = "Proprietary"

    integrations: List[str] = Field(default_factory=list)

    limitations: List[str] = Field(default_factory=list)

    source_url: str

    documentation_url: Optional[str] = None

    tags: List[str] = Field(default_factory=list)

    target_audience: List[str] = Field(default_factory=list)

    technical_stack: List[str] = Field(default_factory=list)

    popularity_score: float = Field(default=0.8, ge=0.0, le=1.0)

    verified: bool = True

    collected_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    provenance_source: str = "seed_verified"

    rating_summary: Optional[RatingSummary] = None

    reviews: List[ProductReview] = Field(default_factory=list)

    testimonials: List[ProductTestimonial] = Field(default_factory=list)

    metadata: Dict[str, Any] = Field(default_factory=dict)

    def compute_expected_cost(
        self,
        team_size: int = 1,
        monthly_requests: int = 0,
        overhead_rate: float = 1.0,
    ) -> float:
        """Project the next 30 days of spend for a team.

        Formula (USD):
          seats     = max(0, team_size - seats_included) * seat_price, if set
          usage     = max(0, monthly_requests - requests_included) * usage_price, if set
          overage   = usage * overage_price, if overage_enabled and overage_price > 0

        Returns 0.0 for free/open-source or when no cost touch points are set.
        """
        pricing = self.pricing
        if not pricing.free_tier_available and pricing.model == PricingModel.OPEN_SOURCE:
            return 0.0

        seat_price = pricing.seat_price_usd_monthly or 0.0
        seats_included = pricing.seats_included or 0

        seats = 0.0
        if seat_price > 0 and team_size > seats_included:
            seats = (team_size - seats_included) * seat_price

        usage_price = pricing.usage_price_usd_per_1k or 0.0
        requests_included = pricing.requests_included or 0
        usage_per_1k = max(0, monthly_requests - requests_included) * (usage_price / 1000.0)

        overage_price = pricing.overage_price_usd_per_1k or 0.0
        overage = 0.0
        if pricing.overage_enabled and overage_price > 0 and monthly_requests > requests_included:
            overage = max(0, monthly_requests - requests_included) * (overage_price / 1000.0)

        return round((seats + usage_per_1k + overage) * overhead_rate, 2)


