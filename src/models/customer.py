"""Customer profile intake: who we serve and the problem the product must fix."""
from datetime import datetime, timezone
from typing import List, Optional

from pydantic import BaseModel, Field


class CustomerEvidence(BaseModel):
    """One crawled source behind a profile field, with the sentences it quotes."""

    url: str = Field(..., min_length=4, max_length=1000)
    title: Optional[str] = Field(default=None, max_length=300)
    quote: Optional[str] = Field(default=None, max_length=1200)
    # Every sentence this source contributed, best first. `quote` stays the
    # primary one so older records and clients keep working.
    quotes: List[str] = Field(default_factory=list)
    source: Optional[str] = Field(default=None, max_length=200)
    method: Optional[str] = Field(default=None, max_length=40)
    # True when the quote is the customer speaking, not a writer about them.
    first_person: bool = False


class CustomerProfileCreate(BaseModel):
    """Intake submitted from the Serve You page."""

    name: str = Field(..., min_length=1, max_length=120)
    evidence: List[CustomerEvidence] = Field(default_factory=list)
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
    evidence: List[CustomerEvidence] = Field(default_factory=list)
    segment: Optional[str] = None
    contact: Optional[str] = None
    pain_points: List[str] = Field(default_factory=list)
    symptoms: List[str] = Field(default_factory=list)
    root_cause: Optional[str] = None
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
