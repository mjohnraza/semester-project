"""Chat agent-run traces: chains, approvals, declines, and customer drafts.

Every mutation also writes an audit event with the run id as its trace id, so the
same run can be followed in the dashboard timeline and the audit inspector.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from src.api.identity import LOCAL_USER_ID
from src.data.agent_run_store import agent_run_store
from src.telemetry.otel_audit import audit_logger

router = APIRouter(prefix="/api/agent-runs", tags=["agent-runs"])

StepStatus = Literal[
    "pending",
    "awaiting_approval",
    "running",
    "completed",
    "declined",
    "failed",
]
RunStatus = Literal["running", "completed", "attention", "declined", "failed"]

_AUDIT_STATUS = {
    "declined": "WARNING",
    "failed": "ERROR",
    "attention": "WARNING",
}


class StepCreate(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    tool: str = Field(..., min_length=1, max_length=48)
    label: str = Field(..., min_length=1, max_length=120)
    status: StepStatus = "pending"


class AgentRunCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    prompt: str = Field(..., min_length=1, max_length=2000)
    kind: Literal["chain", "customer"]
    steps: List[StepCreate] = Field(..., min_length=1, max_length=8)


class StepUpdate(BaseModel):
    status: StepStatus
    detail: Optional[str] = Field(default=None, max_length=4000)


class RunUpdate(BaseModel):
    status: RunStatus
    detail: Optional[str] = Field(default=None, max_length=4000)


def _audit(event_type: str, run: dict, payload: dict, status: str = "SUCCESS") -> None:
    audit_logger.record_event(
        event_type=event_type,
        agent_name="ChatChain",
        payload={
            "run_id": run.get("id"),
            "kind": run.get("kind"),
            "title": run.get("title"),
            **payload,
        },
        trace_id=run.get("id"),
        status=status,
    )


@router.get("")
async def list_agent_runs(limit: int = Query(50, ge=1, le=200)):
    """Newest chat runs first, scoped to the local user."""
    items = agent_run_store.list_for_user(LOCAL_USER_ID, limit=limit)
    return {"count": len(items), "items": items}


@router.post("")
async def create_agent_run(payload: AgentRunCreate):
    """Record the plan the human is about to approve, step by step."""
    run = agent_run_store.create_for_user(
        LOCAL_USER_ID,
        title=payload.title,
        prompt=payload.prompt,
        kind=payload.kind,
        steps=[step.model_dump() for step in payload.steps],
    )
    _audit("agent_run_created", run, {"steps": len(run["steps"])})
    return {"run": run}


@router.get("/{run_id}")
async def get_agent_run(run_id: str):
    run = agent_run_store.get_for_user(LOCAL_USER_ID, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    return {"run": run}


@router.patch("/{run_id}")
async def update_agent_run(run_id: str, payload: RunUpdate):
    run = agent_run_store.update_run(
        LOCAL_USER_ID, run_id, payload.status, payload.detail
    )
    if run is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    _audit(
        "agent_run_updated",
        run,
        {"status": payload.status, "detail": payload.detail or ""},
        _AUDIT_STATUS.get(payload.status, "SUCCESS"),
    )
    return {"run": run}


@router.patch("/{run_id}/steps/{step_id}")
async def update_agent_run_step(run_id: str, step_id: str, payload: StepUpdate):
    run = agent_run_store.update_step(
        LOCAL_USER_ID, run_id, step_id, payload.status, payload.detail
    )
    if run is None:
        raise HTTPException(status_code=404, detail={"error": "not_found"})
    _audit(
        "agent_run_step",
        run,
        {
            "step_id": step_id,
            "status": payload.status,
            "detail": (payload.detail or "")[:600],
        },
        _AUDIT_STATUS.get(payload.status, "SUCCESS"),
    )
    return {"run": run}
