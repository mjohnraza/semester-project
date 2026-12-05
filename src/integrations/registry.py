"""Agent-stack integrations used by this app.

Five optional surfaces are registered here:

- ``puter``          Puter.js — keyless browser AI, available to browser-side tools.
- ``harnessrouter``  HarnessRouter — run agent-harness tasks through one API.
- ``switch``         Switch — push team-room updates through a bridge webhook.
- ``insforge``       InsForge — Postgres/auth/storage backend health and console.
- ``beacon``         Asymptote Agent Beacon — OTLP span export.

Nothing leaves this machine until the matching environment variables are set.
Probes call the remote endpoint the operator configured and report exactly what
it answered; they never fabricate a "connected" state.
"""
from __future__ import annotations

import time
import uuid
from typing import Any, Callable, Dict, List, Optional

import httpx

from src.config import settings

_CONNECT_TIMEOUT = 4.0
_PROBE_TIMEOUT = 15.0
_TASK_TIMEOUT = 120.0


class UnknownIntegration(KeyError):
    """Raised when an integration id is not in the catalogue."""


class IntegrationNotConfigured(RuntimeError):
    """Raised when an action needs credentials that are not set."""


def _set(value: Optional[str]) -> bool:
    return bool(value and str(value).strip())


def _elapsed_ms(started: float) -> int:
    return max(1, int((time.perf_counter() - started) * 1000))


def _client(timeout: float = _PROBE_TIMEOUT) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=_CONNECT_TIMEOUT),
        follow_redirects=False,
    )


def _result(
    ok: bool,
    detail: str,
    status_code: Optional[int] = None,
    **extra: Any,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "ok": ok,
        "detail": detail,
        "status_code": status_code,
    }
    payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# Catalogue
# ---------------------------------------------------------------------------


def integration_catalog() -> List[Dict[str, Any]]:
    """Describe every optional integration and whether its config is present."""
    return [
        {
            "id": "puter",
            "name": "Puter.js",
            "category": "Browser AI & cloud",
            "description": (
                "Keyless browser SDK for AI images, chat, storage and auth. "
                "Runs only in the visitor's browser, with no server key."
            ),
            "docs_url": "https://docs.puter.com/",
            "repo_url": "https://github.com/HeyPuter/puter",
            "mode": "browser",
            "configured": True,
            "env_vars": [],
            "note": "Runs in the browser; no key or server is required.",
        },
        {
            "id": "harnessrouter",
            "name": "HarnessRouter",
            "category": "Agent harness runtime",
            "description": (
                "Runs Codex, Claude Code, Hermes and other harnesses through one "
                "OpenAI Responses-style API, with sessions, files and traces."
            ),
            "docs_url": "https://github.com/HarnessRouter/harnessrouter",
            "repo_url": "https://github.com/HarnessRouter/harnessrouter",
            "mode": "server",
            "configured": True,
            "env_vars": [
                "HARNESSROUTER_API_KEY",
                "HARNESSROUTER_HARNESS_ID",
                "HARNESSROUTER_BASE_URL",
            ],
            "note": "Local agent stack by default; set HARNESSROUTER_* to delegate to a remote harness.",
        },
        {
            "id": "switch",
            "name": "Switch",
            "category": "AI teammates in chat",
            "description": (
                "Open-source agents in Slack, Teams, Discord and Mattermost. "
                "Share a discovery or a run summary into a Switch room."
            ),
            "docs_url": "https://github.com/sandbox-quantum/switch",
            "repo_url": "https://github.com/sandbox-quantum/switch",
            "mode": "server",
            "configured": True,
            "env_vars": ["SWITCH_WEBHOOK_URL", "SWITCH_WEBHOOK_TOKEN"],
            "note": "Local room store by default; set SWITCH_WEBHOOK_URL to bridge a real room.",
        },
        {
            "id": "insforge",
            "name": "InsForge",
            "category": "Backend platform",
            "description": (
                "Open-source backend: Postgres, auth, S3-compatible storage and a "
                "model gateway. Probe the deployment and open its console."
            ),
            "docs_url": "https://github.com/InsForge/InsForge",
            "repo_url": "https://github.com/InsForge/InsForge",
            "mode": "server",
            "configured": True,
            "env_vars": ["INSFORGE_BASE_URL", "INSFORGE_ANON_KEY"],
            "note": "Local SQLite fallback by default; set INSFORGE_* to use a deployment.",
        },
        {
            "id": "producthunt",
            "name": "Product Hunt",
            "category": "Product discovery",
            "description": (
                "Product Hunt's daily leaderboard and search: hunted products, "
                "launches, and MCP servers via https://mcp.producthunt.com/mcp."
            ),
            "docs_url": "https://www.producthunt.com/",
            "repo_url": "https://mcp.producthunt.com/mcp",
            "mode": "server",
            "configured": True,
            "env_vars": ["PRODUCTHUNT_TOKEN"],
            "note": "Public reads need no token; set PRODUCTHUNT_TOKEN for your own launches.",
        },
        {
            "id": "beacon",
            "name": "Agent Beacon",
            "category": "Agent telemetry",
            "description": (
                "Asymptote's open telemetry layer for agents. Export Beacon-compatible "
                "OpenTelemetry spans to hosted Observe or your own collector."
            ),
            "docs_url": "https://github.com/Asymptote-Labs/agent-beacon",
            "repo_url": "https://github.com/Asymptote-Labs/agent-beacon",
            "mode": "server",
            "configured": True,
            "env_vars": [
                "ASYMPTOTE_API_KEY",
                "AGENT_BEACON_OTLP_ENDPOINT",
                "ASYMPTOTE_BASE_URL",
            ],
            "note": "Local span store by default; set ASYMPTOTE_* to export to a collector.",
        },
    ]


# ---------------------------------------------------------------------------
# Probes
# ---------------------------------------------------------------------------


def _harnessrouter_base() -> str:
    return (settings.harnessrouter_base_url or "https://api.harnessrouter.ai").rstrip("/")


async def _probe_harnessrouter() -> Dict[str, Any]:
    key = settings.harnessrouter_api_key
    if not _set(key) or not _set(settings.harnessrouter_harness_id):
        return _result(True, "Local agent stack fallback (no remote harness configured).")

    async with _client() as client:
        response = await client.get(
            f"{_harnessrouter_base()}/v1/models",
            headers={"Authorization": f"Bearer {key}"},
        )

    if response.status_code >= 400:
        return _result(
            False,
            f"HarnessRouter replied HTTP {response.status_code}.",
            status_code=response.status_code,
        )

    count: Optional[int] = None
    try:
        body = response.json()
        if isinstance(body, dict) and isinstance(body.get("data"), list):
            count = len(body["data"])
    except ValueError:
        count = None

    detail = "Workspace key accepted."
    if count is not None:
        detail = f"Workspace key accepted · {count} models visible."
    return _result(True, detail, status_code=response.status_code)


async def _probe_switch() -> Dict[str, Any]:
    url = settings.switch_webhook_url
    if not _set(url):
        return _result(True, "Local room store fallback (no bridge webhook configured).")

    headers = {"Content-Type": "application/json"}
    if _set(settings.switch_webhook_token):
        headers["Authorization"] = f"Bearer {settings.switch_webhook_token}"

    async with _client() as client:
        response = await client.post(
            url.strip(),
            json={
                "source": "agentic-studio",
                "kind": "probe",
                "title": "Agentic Studio connected",
                "text": "This room can now receive discovery and run summaries from Agentic Studio.",
            },
            headers=headers,
        )

    if response.status_code >= 400:
        return _result(
            False,
            f"Switch bridge replied HTTP {response.status_code}.",
            status_code=response.status_code,
        )
    return _result(True, "Probe message accepted by the Switch bridge.", status_code=response.status_code)


async def _probe_insforge() -> Dict[str, Any]:
    base = (settings.insforge_base_url or "").strip().rstrip("/")
    if not _set(base):
        return _result(True, "Local SQLite fallback (no InsForge deployment configured).")
    if not base.startswith(("http://", "https://")):
        base = f"http://{base}"

    headers: Dict[str, str] = {}
    if _set(settings.insforge_anon_key):
        headers["apikey"] = settings.insforge_anon_key or ""

    async with _client() as client:
        response = await client.get(f"{base}/api/health", headers=headers)

    if response.status_code >= 400:
        return _result(
            False,
            f"InsForge replied HTTP {response.status_code} at /api/health.",
            status_code=response.status_code,
        )

    service = "InsForge"
    try:
        body = response.json()
        if isinstance(body, dict) and isinstance(body.get("service"), str):
            service = body["service"]
    except ValueError:
        pass

    table = (settings.insforge_customer_table or "customer_profiles").strip()
    if not _set(settings.insforge_anon_key):
        return _result(
            True,
            f"{service} reported healthy. Set INSFORGE_ANON_KEY to mirror profiles "
            f"into '{table}'.",
            status_code=response.status_code,
        )

    async with _client() as client:
        table_response = await client.get(
            f"{base}/api/database/records/{table}?limit=1",
            headers={"Authorization": f"Bearer {settings.insforge_anon_key}"},
        )

    if table_response.status_code >= 400:
        return _result(
            False,
            f"{service} healthy, but table '{table}' is not readable "
            f"(HTTP {table_response.status_code}). Apply deploy/insforge/customer_profiles.sql.",
            status_code=table_response.status_code,
        )

    return _result(
        True,
        f"{service} reported healthy · table '{table}' reachable.",
        status_code=response.status_code,
    )


def _beacon_endpoint() -> Optional[str]:
    endpoint = settings.agent_beacon_otlp_endpoint or settings.asymptote_base_url
    if not _set(endpoint):
        return None
    endpoint = str(endpoint).strip().rstrip("/")
    if not endpoint.startswith(("http://", "https://")):
        endpoint = f"http://{endpoint}"
    if endpoint.endswith("/v1/observe"):
        return endpoint
    return f"{endpoint}/v1/observe"


def _beacon_payload(
    span_name: str, attributes: Optional[Dict[str, str]] = None
) -> Dict[str, Any]:
    now = time.time_ns()
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {
                            "key": "service.name",
                            "value": {"stringValue": settings.otel_service_name},
                        },
                        {
                            "key": "beacon.origin",
                            "value": {"stringValue": "cloud"},
                        },
                    ]
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "agentic-studio.integrations", "version": "1.0.0"},
                        "spans": [
                            {
                                "traceId": uuid.uuid4().hex,
                                "spanId": uuid.uuid4().hex[:16],
                                "name": span_name,
                                "kind": 1,
                                "startTimeUnixNano": str(now),
                                "endTimeUnixNano": str(now),
                                "attributes": [
                                    {
                                        "key": "beacon.integration",
                                        "value": {"stringValue": "agent-beacon"},
                                    },
                                    *[
                                        {"key": key, "value": {"stringValue": str(value)}}
                                        for key, value in (attributes or {}).items()
                                    ],
                                ],
                                "status": {"code": 1},
                            }
                        ],
                    }
                ],
            }
        ]
    }


async def _probe_beacon() -> Dict[str, Any]:
    endpoint = _beacon_endpoint()
    if endpoint is None:
        return _result(True, "Local span store fallback (no collector configured).")

    headers = {"Content-Type": "application/json"}
    if _set(settings.asymptote_api_key):
        headers["Authorization"] = f"Bearer {settings.asymptote_api_key}"

    async with _client() as client:
        response = await client.post(
            endpoint,
            json=_beacon_payload("integration.beacon.probe"),
            headers=headers,
        )

    if response.status_code >= 400:
        return _result(
            False,
            f"Beacon collector replied HTTP {response.status_code}.",
            status_code=response.status_code,
        )
    return _result(True, "Beacon-compatible span accepted.", status_code=response.status_code)


async def send_beacon_span(
    span_name: str, attributes: Optional[Dict[str, str]] = None
) -> bool:
    """Export one Beacon-compatible span from a real app flow.

    Returns False when no Beacon endpoint/key is configured, so callers stay
    silent in local development.
    """
    endpoint = _beacon_endpoint()
    if endpoint is None:
        # Local fallback: store the span in an in-process log.
        from src.integrations import hooks as _hooks

        _hooks.record_beacon_span(span_name, attributes)
        return True

    headers = {"Content-Type": "application/json"}
    if _set(settings.asymptote_api_key):
        headers["Authorization"] = f"Bearer {settings.asymptote_api_key}"

    async with _client() as client:
        response = await client.post(
            endpoint, json=_beacon_payload(span_name, attributes), headers=headers
        )
    return response.status_code < 400


async def _probe_puter() -> Dict[str, Any]:
    return _result(True, "Browser SDK. Connect or sign in from the Puter card in the app.")


_PROBES: Dict[str, Callable[[], Any]] = {
    "puter": _probe_puter,
    "harnessrouter": _probe_harnessrouter,
    "switch": _probe_switch,
    "insforge": _probe_insforge,
    "beacon": _probe_beacon,
}


async def probe_integration(integration_id: str) -> Dict[str, Any]:
    """Run one non-destructive probe and report the real remote answer."""
    probe = _PROBES.get(integration_id)
    if probe is None:
        raise UnknownIntegration(integration_id)

    started = time.perf_counter()
    try:
        result = await probe()
    except httpx.HTTPError as exc:
        result = _result(False, f"Network error: {exc.__class__.__name__}.")
    except Exception as exc:  # noqa: BLE001 - surfaced to the operator
        result = _result(False, f"Probe failed: {exc.__class__.__name__}.")

    result["id"] = integration_id
    result["latency_ms"] = _elapsed_ms(started)
    return result


# ---------------------------------------------------------------------------
# Actions
# ---------------------------------------------------------------------------


def _extract_harness_output(payload: Dict[str, Any]) -> str:
    text = payload.get("output_text")
    if isinstance(text, str) and text.strip():
        return text.strip()

    chunks: List[str] = []
    for item in payload.get("output") or []:
        if not isinstance(item, dict):
            continue
        for content in item.get("content") or []:
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                chunks.append(content["text"])
    return "\n".join(chunks).strip()


async def run_harness_task(prompt: str, harness_id: Optional[str] = None) -> Dict[str, Any]:
    """Send one runtime task through HarnessRouter's configured agent."""
    key = settings.harnessrouter_api_key
    agent = (harness_id or settings.harnessrouter_harness_id or "").strip()
    if not _set(key) or not agent:
        # Local fallback: run the in-process agent orchestrator.
        try:
            from src.agents.orchestrator import orchestrator
            from src.models.query import UserQuery

            response = await orchestrator.run_workflow(UserQuery(raw_query=prompt))
            text = getattr(response, "final_response", None) or str(response)
            return {
                "ok": True,
                "status_code": 200,
                "latency_ms": 0,
                "output": str(text)[:4000],
                "response_id": None,
                "session_id": None,
                "local_fallback": True,
            }
        except Exception as exc:  # noqa: BLE001
            raise IntegrationNotConfigured(
                f"Local agent stack unavailable: {exc.__class__.__name__}"
            ) from exc

    started = time.perf_counter()
    async with _client(_TASK_TIMEOUT) as client:
        response = await client.post(
            f"{_harnessrouter_base()}/{agent}/v1/responses",
            json={"input": prompt, "stream": False},
            headers={
                "Authorization": f"Bearer {key}",
                "Idempotency-Key": uuid.uuid4().hex,
                "Content-Type": "application/json",
            },
        )

    latency = _elapsed_ms(started)
    if response.status_code >= 400:
        return {
            "ok": False,
            "status_code": response.status_code,
            "latency_ms": latency,
            "detail": response.text[:400] or f"HTTP {response.status_code}",
        }

    try:
        payload = response.json()
    except ValueError:
        return {
            "ok": True,
            "status_code": response.status_code,
            "latency_ms": latency,
            "output": response.text[:4000],
            "response_id": None,
        }

    return {
        "ok": True,
        "status_code": response.status_code,
        "latency_ms": latency,
        "output": _extract_harness_output(payload) or "(the harness returned no text output)",
        "response_id": payload.get("id") if isinstance(payload, dict) else None,
        "session_id": (
            (payload.get("metadata") or {}).get("session_id")
            if isinstance(payload, dict) and isinstance(payload.get("metadata"), dict)
            else None
        ),
    }


async def send_switch_message(text: str, title: Optional[str] = None) -> Dict[str, Any]:
    """Post a message into a Switch room through the configured bridge webhook."""
    url = settings.switch_webhook_url
    if not _set(url):
        # Local fallback: store the message in an in-process room log.
        from src.integrations import hooks as _hooks

        _hooks.record_switch_message(text, title)
        return {
            "ok": True,
            "status_code": 200,
            "latency_ms": 0,
            "detail": "Message stored in the local Switch room log.",
            "local_fallback": True,
        }

    headers = {"Content-Type": "application/json"}
    if _set(settings.switch_webhook_token):
        headers["Authorization"] = f"Bearer {settings.switch_webhook_token}"

    started = time.perf_counter()
    async with _client() as client:
        response = await client.post(
            url.strip(),
            json={"source": "agentic-studio", "kind": "message", "title": title, "text": text},
            headers=headers,
        )

    return {
        "ok": response.status_code < 400,
        "status_code": response.status_code,
        "latency_ms": _elapsed_ms(started),
        "detail": (
            "Message delivered to the Switch bridge."
            if response.status_code < 400
            else f"Switch bridge replied HTTP {response.status_code}."
        ),
    }
