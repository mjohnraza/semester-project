"""Customer profile intake: who we serve and the problem the product must fix."""
from datetime import datetime, timezone
from typing import List, Optional

from pydantic import BaseModel, Field


class CustomerProfileCreate(BaseModel):
    """Intake submitted from the Serve You page."""

    name: str = Field(..., min_length=1, max_length=120)
    segment: Optional[str] = Field(default=None, max_length=160)
    contact: Optional[str] = Field(default=None, max_length=200)
    pain_points: List[str] = Field(default_factory=list)
    symptoms: List[str] = Field(default_factory=list)
    root_cause: Optional[str] = Field(default=None, max_length=4000)
    notes: Optional[str] = Field(default=None, max_length=4000)


class CustomerProfile(BaseModel):
    """Persisted customer profile, scoped to its owner."""

    id: str
    user_id: str
    name: str
    segment: Optional[str] = None
    contact: Optional[str] = None
    pain_points: List[str] = Field(default_factory=list)
    symptoms: List[str] = Field(default_factory=list)
    root_cause: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
