"""Audit and telemetry models."""
from datetime import datetime, timezone
from typing import Any, Dict, Optional
from pydantic import BaseModel, Field


class AuditEvent(BaseModel):
    event_id: str
    trace_id: str
    span_id: str
    event_type: str  # e.g., "query_received", "retrieval_completed", "ranking_done", "evidence_verified"
    agent_name: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    payload: Dict[str, Any] = Field(default_factory=dict)
    latency_ms: Optional[float] = None
    status: str = "SUCCESS"  # SUCCESS, WARNING, ERROR
    error_message: Optional[str] = None
