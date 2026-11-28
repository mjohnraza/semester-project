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


class PricingDetail(BaseModel):
    model: PricingModel = PricingModel.FREEMIUM
    starting_price_usd_monthly: Optional[float] = 0.0
    free_tier_available: bool = True
    details: Optional[str] = None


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
