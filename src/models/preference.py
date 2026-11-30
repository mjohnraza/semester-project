"""Schemas for Human-in-the-Loop Preference Learning."""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class CollectPairRequest(BaseModel):
    """User submits two products and chooses the better fit."""

    product_a_id: str = Field(..., description="First candidate product id")
    product_b_id: str = Field(..., description="Second candidate product id")
    chosen: str = Field(..., description="Which product the user prefers: 'a' or 'b'")
    reason: str = Field(
        default="",
        description="Short justification (e.g. 'better fits budget and open-source requirement')",
    )
    scores: Optional[Dict[str, float]] = Field(
        default=None, description="Optional per-product scores used for learning"
    )
    context: Optional[Dict[str, Any]] = Field(
        default=None, description="Extra context supplied by the frontend"
    )


class CompareRequest(BaseModel):
    """Same shape as CollectPairRequest; the stored pair is not yet applied."""

    product_a_id: str
    product_b_id: str
    chosen: str
    reason: str = ""
    scores: Optional[Dict[str, float]] = None
    context: Optional[Dict[str, Any]] = None


class CompareResponse(BaseModel):
    """Response returned after a pair is collected."""

    id: str
    slug: str
    status: str
    recorded_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class ConfirmRequest(BaseModel):
    """Transition a collected pair to a confirmed, model-applied preference."""

    pair_id: str
    chosen_product_id: str
    products: List[str] = Field(
        default_factory=list, description="Ids of products that were compared"
    )
    reason: str = ""


class FeedbackRequest(BaseModel):
    """Per-pair feedback: score and optional comment."""

    pair_id: str
    score: float = Field(..., ge=-1.0, le=1.0)
    comment: Optional[str] = None


class FeedbackResponse(BaseModel):
    """Response after an individual feedback record is stored."""

    id: str
    slug: str
    status: str
    created_at: str


class ListPairsResponse(BaseModel):
    """Paginated list of preference pairs for a slug."""

    count: int
    pairs: List["PreferenceRead"] = Field(default_factory=list)


class PreferenceRead(BaseModel):
    """Public representation of a stored preference pair."""

    id: str
    slug: str
    query_text: str
    product_a_id: str
    product_b_id: str
    chosen: str
    reason: str
    status: str
    data: Dict[str, Any] = Field(default_factory=dict)
    created_at: str
    recorded_at: str


class PreferenceStatusResponse(BaseModel):
    """Simple status response for creating/updating one preference item."""

    id: str
    slug: str
    status: str
    created_at: str
