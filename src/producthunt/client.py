"""Client for Product Hunt's hosted MCP server (https://mcp.producthunt.com/mcp)."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

import httpx

from src.config import settings

logger = logging.getLogger(__name__)

PH_MCP_URL = "https://mcp.producthunt.com/mcp"
_REQUEST_TIMEOUT = 20.0


class ProductHuntClient:
    """Minimal JSON-RPC client for the Product Hunt MCP endpoint."""

    def __init__(self, base_url: str = PH_MCP_URL, token: Optional[str] = None):
        self.base_url = base_url.rstrip("/")
        self.token = token

    async def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Invoke an MCP tool and return its parsed result payload."""
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT) as client:
            response = await client.post(self.base_url, json=payload, headers=headers)
            response.raise_for_status()
            body = response.json()

        if "error" in body:
            raise RuntimeError(f"Product Hunt MCP error: {body['error']}")

        result = body.get("result") or {}
        # The MCP returns content blocks; the structured JSON is in a text block.
        for block in result.get("content") or []:
            text = block.get("text") if isinstance(block, dict) else None
            if isinstance(text, str) and text.lstrip().startswith("{"):
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    continue
        # Fall back to the raw result if no JSON block was found.
        return result

    async def list_tools(self) -> List[Dict[str, Any]]:
        payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        async with httpx.AsyncClient(timeout=_REQUEST_TIMEOUT) as client:
            response = await client.post(self.base_url, json=payload, headers=headers)
            response.raise_for_status()
            body = response.json()
        return (body.get("result") or {}).get("tools") or []


# Module-level singleton. Token comes from settings if configured.
_token = getattr(settings, "producthunt_token", None)
producthunt_client = ProductHuntClient(token=_token)