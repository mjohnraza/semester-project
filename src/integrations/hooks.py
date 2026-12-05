"""Apply the agent stack inside the app's own flows.

Each hook is best-effort and fire-and-forget: the request never waits on an
external service, nothing runs unless that integration is configured, and a
failure is logged at debug level instead of surfacing to the user.

Every hook records its outcome, so ``/api/health`` and the sidebar can show
whether each integration is configured, idle, or failing.

Wired here:
- InsForge mirrors captured customer profiles into Postgres (records API).
- Firebase mirrors the same profiles, with their evidence, into Firestore.
- Switch receives room notifications for captured profiles and drafts.
- Agent Beacon receives OpenTelemetry spans for the same events.
"""
from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from src.config import settings
from src.integrations.registry import send_beacon_span

logger = logging.getLogger(__name__)

_STATE_LOCK = threading.Lock()
_STATE: Dict[str, Dict[str, Any]] = {}

# Local fallback stores for integrations without remote credentials.
_LOCAL_SWITCH_MESSAGES: List[Dict[str, Any]] = []
_LOCAL_BEACON_SPANS: List[Dict[str, Any]] = []
_LOCAL_INSFORGE_PROFILES: List[Dict[str, Any]] = []


def record_switch_message(text: str, title: Optional[str] = None) -> None:
    """Store a Switch message in the local fallback room log."""
    with _STATE_LOCK:
        _LOCAL_SWITCH_MESSAGES.append(
            {"title": title, "text": text, "at": datetime.now(timezone.utc).isoformat()}
        )
        if len(_LOCAL_SWITCH_MESSAGES) > 200:
            del _LOCAL_SWITCH_MESSAGES[:-200]


def record_beacon_span(span_name: str, attributes: Optional[Dict[str, str]] = None) -> None:
    """Store a Beacon span in the local fallback span log."""
    with _STATE_LOCK:
        _LOCAL_BEACON_SPANS.append(
            {
                "name": span_name,
                "attributes": dict(attributes or {}),
                "at": datetime.now(timezone.utc).isoformat(),
            }
        )
        if len(_LOCAL_BEACON_SPANS) > 500:
            del _LOCAL_BEACON_SPANS[:-500]


def _record_local_insforge(record: Dict[str, Any], brief: str) -> None:
    """Store a mirrored customer profile in the local fallback store."""
    with _STATE_LOCK:
        _LOCAL_INSFORGE_PROFILES.append(
            {"record": dict(record), "brief": brief, "at": datetime.now(timezone.utc).isoformat()}
        )
        if len(_LOCAL_INSFORGE_PROFILES) > 200:
            del _LOCAL_INSFORGE_PROFILES[:-200]


def record_event(integration_id: str, ok: bool, detail: str = "") -> None:
    """Record the outcome of the last real call to one integration."""
    with _STATE_LOCK:
        entry = _STATE.setdefault(integration_id, {"events": 0})
        entry["events"] = int(entry.get("events", 0)) + 1
        entry["last_ok"] = bool(ok)
        entry["last_detail"] = (detail or "")[:300]
        entry["last_event_at"] = datetime.now(timezone.utc).isoformat()


def _is_configured(integration_id: str) -> bool:
    from src.integrations.registry import integration_catalog

    return any(
        item["id"] == integration_id and item.get("configured")
        for item in integration_catalog()
    )


def integration_health() -> List[Dict[str, Any]]:
    """Configured / idle / failing state for every registered integration."""
    from src.integrations.registry import integration_catalog

    with _STATE_LOCK:
        snapshot = {key: dict(value) for key, value in _STATE.items()}

    health: List[Dict[str, Any]] = []
    for item in integration_catalog():
        configured = bool(item.get("configured"))
        state_entry = snapshot.get(item["id"], {})
        last_ok = state_entry.get("last_ok")
        if not configured:
            state = "idle"
        elif last_ok is False:
            state = "failing"
        else:
            state = "configured"
        health.append(
            {
                "id": item["id"],
                "name": item["name"],
                "state": state,
                "configured": configured,
                "events": int(state_entry.get("events", 0)),
                "last_ok": last_ok,
                "last_detail": state_entry.get("last_detail"),
                "last_event_at": state_entry.get("last_event_at"),
                "detail": state_entry.get("last_detail") or item.get("note", ""),
            }
        )
    return health


def _schedule(coro: Any) -> None:
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    task = loop.create_task(coro)
    task.add_done_callback(_drop_failure)


def _drop_failure(task: "asyncio.Task[Any]") -> None:
    try:
        task.result()
    except asyncio.CancelledError:
        return
    except Exception:  # noqa: BLE001 - hooks must never break a request
        logger.debug("Agent-stack hook failed", exc_info=True)


def _insforge_base() -> Optional[str]:
    base = (settings.insforge_base_url or "").strip().rstrip("/")
    if not base:
        return None
    if not base.startswith(("http://", "https://")):
        base = f"http://{base}"
    return base


async def _mirror_customer(record: Dict[str, Any], brief: str) -> None:
    base = _insforge_base()
    if base is None or not settings.insforge_anon_key:
        record_event("insforge", True, "Profile stored in the local fallback store.")
        _record_local_insforge(record, brief)
        return

    table = (settings.insforge_customer_table or "customer_profiles").strip()
    headers = {
        "Authorization": f"Bearer {settings.insforge_anon_key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=representation",
    }
    body = [
        {
            "profile_id": record.get("id"),
            "name": record.get("name"),
            "segment": record.get("segment"),
            "contact": record.get("contact"),
            "pain_points": record.get("pain_points") or [],
            "symptoms": record.get("symptoms") or [],
            "root_cause": record.get("root_cause"),
            "notes": record.get("notes"),
            "brief": brief,
            "updated_at": record.get("updated_at"),
        }
    ]

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
            response = await client.post(
                f"{base}/api/database/records/{table}", headers=headers, json=body
            )
    except httpx.HTTPError as exc:
        record_event("insforge", False, f"Mirror request failed: {exc.__class__.__name__}")
        raise

    if response.status_code >= 400:
        record_event(
            "insforge",
            False,
            f"Mirror rejected HTTP {response.status_code} for table '{table}'.",
        )
        logger.info("InsForge profile mirror rejected: HTTP %s", response.status_code)
        return

    record_event("insforge", True, f"Profile mirrored to '{table}'.")


def firebase_fields(record: Dict[str, Any], brief: str) -> Dict[str, Any]:
    """Firestore REST field map for one captured profile (pure, so it is testable)."""

    def string(value: Any) -> Dict[str, str]:
        return {"stringValue": "" if value is None else str(value)}

    def strings(values: Any) -> Dict[str, Any]:
        return {
            "arrayValue": {
                "values": [string(item) for item in (values or []) if item is not None]
            }
        }

    return {
        "profile_id": string(record.get("id")),
        "name": string(record.get("name")),
        "segment": string(record.get("segment")),
        "contact": string(record.get("contact")),
        "pain_points": strings(record.get("pain_points")),
        "symptoms": strings(record.get("symptoms")),
        "root_cause": string(record.get("root_cause")),
        "notes": string(record.get("notes")),
        "brief": string(brief),
        "evidence": strings(
            json.dumps(item, ensure_ascii=False) for item in record.get("evidence") or []
        ),
        "updated_at": string(record.get("updated_at")),
    }


async def _mirror_firebase(record: Dict[str, Any], brief: str) -> None:
    """Write a captured profile and its evidence into Firestore."""
    project = (settings.firebase_project_id or "").strip()
    api_key = (settings.firebase_api_key or "").strip()
    doc_id = str(record.get("id") or "").strip()
    if not project or not api_key or not doc_id:
        return

    collection = (settings.firebase_customer_collection or "customer_profiles").strip()
    url = (
        f"https://firestore.googleapis.com/v1/projects/{project}"
        f"/databases/(default)/documents/{collection}/{doc_id}?key={api_key}"
    )

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
            response = await client.patch(
                url, json={"fields": firebase_fields(record, brief)}
            )
    except httpx.HTTPError as exc:
        record_event("firebase", False, f"Mirror request failed: {exc.__class__.__name__}")
        raise

    if response.status_code >= 400:
        record_event(
            "firebase", False, f"Firestore rejected HTTP {response.status_code}."
        )
        logger.info("Firebase profile mirror rejected: HTTP %s", response.status_code)
        return

    record_event("firebase", True, f"Profile written to Firestore '{collection}'.")


async def _notify_switch(text: str, title: str) -> None:
    url = (settings.switch_webhook_url or "").strip()
    if not url:
        return

    headers = {"Content-Type": "application/json"}
    if settings.switch_webhook_token:
        headers["Authorization"] = f"Bearer {settings.switch_webhook_token}"

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0)) as client:
            response = await client.post(
                url,
                json={
                    "source": "agentic-studio",
                    "kind": "event",
                    "title": title,
                    "text": text,
                },
                headers=headers,
            )
    except httpx.HTTPError as exc:
        record_event("switch", False, f"Bridge request failed: {exc.__class__.__name__}")
        raise

    if response.status_code >= 400:
        record_event("switch", False, f"Bridge replied HTTP {response.status_code}.")
        return
    record_event("switch", True, "Event delivered to the Switch bridge.")


def after_customer_profile(record: Dict[str, Any], brief: str) -> None:
    """Mirror, announce and trace a captured customer profile."""
    if _is_configured("insforge"):
        _schedule(_mirror_customer(record, brief))

    if (settings.firebase_project_id or "").strip() and (
        settings.firebase_api_key or ""
    ).strip():
        _schedule(_mirror_firebase(record, brief))

    if _is_configured("switch"):
        summary = f"New customer profile: {record.get('name') or 'unnamed'}"
        if record.get("segment"):
            summary += f" ({record['segment']})"
        summary += f"\n{brief}"
        _schedule(_notify_switch(summary, "Serve Your Customers"))

    if _is_configured("beacon"):
        _schedule(
            _record_beacon(
                "customer.profile.captured",
                {
                    "customer.name": str(record.get("name") or ""),
                    "customer.segment": str(record.get("segment") or ""),
                    "customer.pain_points": str(len(record.get("pain_points") or [])),
                    "customer.symptoms": str(len(record.get("symptoms") or [])),
                },
            )
        )


def after_draft_generated(brief: str, source: str) -> None:
    """Trace product-concept generation, whichever engine produced it."""
    if _is_configured("beacon"):
        _schedule(
            _record_beacon(
                "draft.generated",
                {
                    "draft.source": source,
                    "draft.brief_length": str(len(brief)),
                },
            )
        )

    if _is_configured("switch"):
        _schedule(
            _notify_switch(
                f"Product draft generated ({source}):\n{brief[:600]}",
                "Draft Studio",
            )
        )


async def _record_beacon(span_name: str, attributes: Dict[str, str]) -> None:
    """Export a span and record whether the collector accepted it."""
    ok = await send_beacon_span(span_name, attributes)
    record_event("beacon", ok, "Span exported." if ok else "Span was not exported.")
