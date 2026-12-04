"""API surface for the optional agent-stack integrations.

Server-side keys stay here; the browser only ever receives readiness flags and
the remote endpoint's own answer to a probe.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.integrations.registry import (
    IntegrationNotConfigured,
    UnknownIntegration,
    integration_catalog,
    probe_integration,
    run_harness_task,
    send_switch_message,
)

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


class HarnessTaskRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=8000)
    harness_id: Optional[str] = Field(default=None, max_length=120)


class SwitchMessageRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    title: Optional[str] = Field(default=None, max_length=160)


@router.get("")
async def list_integrations():
    """List the optional integrations and whether their configuration is present."""
    return {"integrations": integration_catalog()}


@router.post("/harnessrouter/tasks")
async def create_harness_task(payload: HarnessTaskRequest):
    """Run one runtime task through the configured HarnessRouter agent."""
    try:
        return await run_harness_task(payload.prompt.strip(), harness_id=payload.harness_id)
    except IntegrationNotConfigured as exc:
        raise HTTPException(
            status_code=409,
            detail={"error": "not_configured", "message": str(exc)},
        ) from exc


@router.post("/switch/messages")
async def create_switch_message(payload: SwitchMessageRequest):
    """Post a message into a Switch room through the configured bridge."""
    try:
        return await send_switch_message(payload.text.strip(), title=payload.title)
    except IntegrationNotConfigured as exc:
        raise HTTPException(
            status_code=409,
            detail={"error": "not_configured", "message": str(exc)},
        ) from exc


@router.post("/{integration_id}/test")
async def test_integration(integration_id: str):
    """Probe one integration without mutating anything."""
    try:
        return await probe_integration(integration_id)
    except UnknownIntegration as exc:
        raise HTTPException(
            status_code=404,
            detail={"error": "unknown_integration", "message": f"Unknown integration: {integration_id}"},
        ) from exc
