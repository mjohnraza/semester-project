"""Serve Your Customers profile API.

Profiles belong to the single local user; no endpoint accepts a client-supplied
owner id. The brief used by Radar and Create is derived from the stored profile.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from src.api.identity import LOCAL_USER_ID
from src.data.customer_store import customer_store
from src.integrations.hooks import after_customer_profile
from src.models.customer import CustomerProfile, CustomerProfileCreate
from src.research.customer_draft import draft_customer_profile
from src.telemetry.otel_audit import audit_logger

router = APIRouter(prefix="/api/customers", tags=["customers"])


def _sentence(value: str) -> str:
    """Drop the trailing period so the brief does not end up with two."""
    return value.strip().rstrip(".")


def _brief(profile: CustomerProfile) -> str:
    """A deterministic product brief from the stored customer profile."""
    who = profile.name
    if profile.segment:
        who = f"{who} ({profile.segment})"
    lines = [
        f"Build a digital product for {who}.",
        f"Pain points: {_sentence(', '.join(profile.pain_points)) or 'not captured'}.",
        f"Symptoms: {_sentence(', '.join(profile.symptoms)) or 'not captured'}.",
        f"Root cause: {_sentence(profile.root_cause or '') or 'not captured'}.",
        "Fix the root cause rather than only the visible symptoms.",
    ]
    if profile.notes:
        lines.append(f"Context: {profile.notes}")
    return "\n".join(lines)


class CustomerDraftRequest(BaseModel):
    """A prompt from the chat; the draft is never saved automatically."""

    brief: str = Field(..., min_length=2, max_length=2000)
    use_web_search: bool = True


@router.post("/draft")
async def draft_customer_from_chat(payload: CustomerDraftRequest):
    """Research a customer-profile artifact for the chat to approve or decline."""
    result = await draft_customer_profile(payload.brief, payload.use_web_search)
    audit_logger.record_event(
        event_type="customer_profile_drafted",
        agent_name="CustomerResearcher",
        payload={
            "user_id": LOCAL_USER_ID,
            "brief_length": len(payload.brief),
            "web_search_used": result["web_search_used"],
            "evidence_count": len(result["evidence"]),
            "pages_crawled": result["retrieval"]["pages_crawled"],
            "quoted_sentences": result["retrieval"]["quotes"],
            "channels": result["retrieval"].get("channels", {}),
            "grounded": result["grounded"],
            "inspiration": result["inspiration"],
        },
        status="SUCCESS" if result["evidence"] else "WARNING",
    )
    return result


@router.get("")
async def list_customer_profiles():
    """List captured customer profiles, newest first."""
    items = customer_store.list_for_user(LOCAL_USER_ID)
    return {"count": len(items), "items": items}


@router.post("")
async def create_customer_profile(payload: CustomerProfileCreate):
    """Capture a customer profile from the Serve You intake."""
    profile = customer_store.create_for_user(LOCAL_USER_ID, payload)
    brief = _brief(profile)
    after_customer_profile(profile.model_dump(mode="json"), brief)
    return {"profile": profile, "brief": brief}


@router.get("/{profile_id}")
async def get_customer_profile(profile_id: str):
    """Read one profile plus the brief it produces."""
    profile = customer_store.get_for_user(LOCAL_USER_ID, profile_id)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail={"error": "not_found", "message": "Customer profile not found"},
        )
    return {"profile": profile, "brief": _brief(profile)}


@router.patch("/{profile_id}")
async def update_customer_profile(profile_id: str, payload: CustomerProfileCreate):
    """Replace a profile's captured fields."""
    profile = customer_store.update_for_user(LOCAL_USER_ID, profile_id, payload)
    if profile is None:
        raise HTTPException(
            status_code=404,
            detail={"error": "not_found", "message": "Customer profile not found"},
        )
    brief = _brief(profile)
    after_customer_profile(profile.model_dump(mode="json"), brief)
    return {"profile": profile, "brief": brief}


@router.delete("/{profile_id}")
async def delete_customer_profile(profile_id: str):
    """Delete a captured profile."""
    if not customer_store.remove_for_user(LOCAL_USER_ID, profile_id):
        raise HTTPException(
            status_code=404,
            detail={"error": "not_found", "message": "Customer profile not found"},
        )
    return {"status": "removed", "profile_id": profile_id}
