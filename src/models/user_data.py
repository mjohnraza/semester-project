"""Request bodies for the single-user saved list and vault."""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from src.models.product import DigitalProduct


class SavedProductCreate(BaseModel):
    """Request to bookmark a product in the shortlist."""

    product_id: str
    note: Optional[str] = Field(default=None, max_length=500)


class SavedProductRecord(BaseModel):
    """Saved product shortlist item."""

    user_id: str
    product_id: str
    note: Optional[str] = None
    saved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class VaultItemCreate(BaseModel):
    """Request to save any product (live web or catalog) into the Vault."""

    product: DigitalProduct
    note: Optional[str] = Field(default=None, max_length=500)


class VaultItemRecord(BaseModel):
    """Persisted Vault item containing full product snapshot."""

    user_id: str
    product_id: str
    product: DigitalProduct
    note: Optional[str] = None
    saved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HistoryEntryRecord(BaseModel):
    """Persisted search and viewing history record."""

    id: str
    user_id: str
    query: str
    result_count: int
    top_items: List[Dict[str, Any]] = Field(default_factory=list)
    viewed_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
