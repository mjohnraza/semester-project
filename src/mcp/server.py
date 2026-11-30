"""Model Context Protocol (MCP) server with a real JSON-RPC 2.0 transport.

The tool catalogue is exposed over the MCP JSON-RPC framing used by MCP clients:
``initialize``, ``ping``, ``tools/list`` and ``tools/call``. ``run_stdio`` serves
it on stdin/stdout for stdio clients; the FastAPI layer mounts the same handler
for HTTP clients.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from typing import Any, Dict, List, Optional

from src.appstore.service import appstore_service
from src.data.appstore import storefront_catalog
from src.data.crawler import CrawlError, crawler
from src.data.loader import catalog
from src.models.query import UserQuery
from src.retrieval.hybrid_retriever import HybridRetriever
from src.security.url_guard import BlockedURLError
from src.telemetry.otel_audit import audit_logger

logger = logging.getLogger("mcp_server")

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "agentic-product-recommender", "version": "0.1.0"}

# Tool name -> (required scope for the HTTP transport). The stdio transport is
# a local process owned by the operator and needs no OAuth scope.
TOOL_SCOPES: Dict[str, str] = {
    "search_products": "read:products",
    "crawl_product_page": "write:crawl",
    "rank_recommendations": "run:recommend",
    "verify_product_claims": "read:products",
    "get_audit_telemetry": "read:audit",
    "appstore_board": "read:products",
    "appstore_term": "read:products",
    "appstore_markets": "read:products",
    "appstore_check": "write:crawl",
}


class MCPProtocolError(Exception):
    """JSON-RPC error carrying a protocol error code."""

    def __init__(self, code: int, message: str, data: Optional[Any] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class MCPServer:
    """Model Context Protocol server: tool catalogue plus JSON-RPC dispatch."""

    def __init__(self):
        self.retriever = HybridRetriever()

    # ------------------------------------------------------------------ tools
    def list_tools(self) -> List[Dict[str, Any]]:
        """Return the MCP tool manifest (``inputSchema`` per the spec)."""
        return [
            {
                "name": "search_products",
                "description": (
                    "Hybrid BM25 + vector search over the verified digital-product catalog."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Natural language query"},
                        "top_k": {
                            "type": "integer",
                            "description": "Number of items to retrieve",
                            "default": 5,
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "crawl_product_page",
                "description": (
                    "Fetch a public product page through the SSRF-safe fetcher and return "
                    "its extracted source text."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "Public http(s) product URL"},
                    },
                    "required": ["url"],
                },
            },
            {
                "name": "rank_recommendations",
                "description": (
                    "Run the multi-agent recommendation workflow for a prompt and constraints."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "User requirement prompt"},
                        "max_budget": {
                            "type": "number",
                            "description": "Maximum monthly budget in USD",
                        },
                    },
                    "required": ["prompt"],
                },
            },
            {
                "name": "verify_product_claims",
                "description": "Check claimed features against a catalog product record.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "string", "description": "Product ID slug"},
                        "claimed_features": {
                            "type": "array",
                            "items": {"type": "string"},
                        },
                    },
                    "required": ["product_id", "claimed_features"],
                },
            },
            {
                "name": "get_audit_telemetry",
                "description": "Retrieve audit trace events for a given trace_id.",
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string", "description": "Trace ID to inspect"},
                    },
                    "required": ["trace_id"],
                },
            },
            {
                "name": "appstore_markets",
                "description": (
                    "List supported App Store storefronts with their verified storefront "
                    "and language ids."
                ),
                "inputSchema": {"type": "object", "properties": {}},
            },
            {
                "name": "appstore_board",
                "description": (
                    "Return the keyword board for one tracked app: concepts as rows, markets "
                    "as columns, with rank/volume/difficulty/verdict. Missing measurements "
                    "are null with verdict 'unchecked', never zero. The HTTP transport "
                    "injects user_id from the authenticated caller."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "app_id": {"type": "string", "description": "Tracked App Store app id"},
                        "user_id": {"type": "string", "description": "Owner id (stdio only)"},
                    },
                    "required": ["app_id"],
                },
            },
            {
                "name": "appstore_term",
                "description": (
                    "Return one phrase's top apps, rank history and hint depth in one market. "
                    "Null means not measured; null is never reported as zero."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "app_id": {"type": "string"},
                        "text": {"type": "string"},
                        "storefront": {"type": "string", "description": "Two-letter market code"},
                        "user_id": {"type": "string", "description": "Owner id (stdio only)"},
                    },
                    "required": ["app_id", "text", "storefront"],
                },
            },
            {
                "name": "appstore_check",
                "description": (
                    "Measure tracked phrases for one app through the real App Store search. "
                    "Runs immediately under the tool guard (no background queue); may take "
                    "up to a minute. Skips pairs already measured today unless force=true."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "app_id": {"type": "string"},
                        "force": {"type": "boolean", "default": False},
                        "max_pairs": {"type": "integer", "default": 10},
                        "user_id": {"type": "string", "description": "Owner id (stdio only)"},
                    },
                    "required": ["app_id"],
                },
            },
        ]

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute an MCP tool call."""
        logger.info("MCP tools/call: %s", name)

        if name == "search_products":
            query_text = str(arguments.get("query", ""))
            top_k = int(arguments.get("top_k", 5))
            query = UserQuery(raw_query=query_text, top_k=max(1, min(top_k, 20)), include_web_search=False)
            results = await self.retriever.retrieve(query)
            return {
                "results": [
                    {
                        "id": product.id,
                        "name": product.name,
                        "score": round(score, 4),
                        "pricing": product.pricing.model.value,
                        "url": product.source_url,
                        "verified": product.verified,
                    }
                    for product, score in results
                ]
            }

        if name == "crawl_product_page":
            url = str(arguments.get("url", ""))
            try:
                data = await crawler.scrape_url(url)
            except (CrawlError, BlockedURLError) as exc:
                return {"error": str(exc), "fetched": False}
            return {"fetched": True, "data": data}

        if name == "rank_recommendations":
            from src.agents.orchestrator import orchestrator

            prompt = str(arguments.get("prompt", ""))
            budget = arguments.get("max_budget")
            query = UserQuery(
                raw_query=prompt,
                max_monthly_budget=float(budget) if budget is not None else None,
            )
            response = await orchestrator.run_workflow(query)
            return response.model_dump(mode="json")

        if name == "verify_product_claims":
            product_id = str(arguments.get("product_id", ""))
            claimed = [str(feature) for feature in arguments.get("claimed_features", []) or []]
            product = catalog.get_by_id(product_id)
            if not product:
                return {"error": f"Product {product_id} not found in catalog", "verified": False}

            record = " ".join(
                [product.name, product.description, " ".join(product.features), " ".join(product.tags)]
            ).lower()
            matched = [claim for claim in claimed if claim.lower() in record]
            unverified = [claim for claim in claimed if claim not in matched]
            return {
                "product_id": product_id,
                "verified": len(unverified) == 0,
                "matched_features": matched,
                "unverified_features": unverified,
                "source_url": product.source_url,
            }

        if name == "get_audit_telemetry":
            trace_id = str(arguments.get("trace_id", ""))
            events = audit_logger.get_events_for_trace(trace_id)
            return {"trace_id": trace_id, "events": [event.model_dump(mode="json") for event in events]}

        if name == "appstore_markets":
            return {"markets": storefront_catalog()}

        if name.startswith("appstore_"):
            user_id = str(arguments.get("user_id") or "")
            if not user_id:
                raise MCPProtocolError(
                    -32602,
                    "appstore tools need a user_id; the HTTP transport injects it from the caller.",
                )
            app_id = str(arguments.get("app_id") or "")
            try:
                if name == "appstore_board":
                    return appstore_service.board(user_id, app_id)
                if name == "appstore_term":
                    return appstore_service.term_detail(
                        user_id,
                        app_id,
                        str(arguments.get("text") or ""),
                        str(arguments.get("storefront") or ""),
                    )
                if name == "appstore_check":
                    from src.optimization.tool_guard import tool_guard

                    force = bool(arguments.get("force", False))
                    max_pairs = int(arguments.get("max_pairs", 10))
                    return await tool_guard.run_async(
                        "appstore_check",
                        {"user_id": user_id, "app_id": app_id, "force": force, "max_pairs": max_pairs},
                        lambda: appstore_service.run_check(
                            user_id, app_id, force=force, max_pairs=max_pairs
                        ),
                    )
            except KeyError as exc:
                raise MCPProtocolError(-32602, str(exc)) from exc
            except ValueError as exc:
                raise MCPProtocolError(-32602, str(exc)) from exc

        raise MCPProtocolError(-32602, f"Unknown tool: {name}")

    # -------------------------------------------------------------- transport
    @staticmethod
    def _result(request_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    @staticmethod
    def _error(request_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
        error: Dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return {"jsonrpc": "2.0", "id": request_id, "error": error}

    async def handle_message(self, message: Any) -> Optional[Dict[str, Any]]:
        """Handle one JSON-RPC message; returns None for notifications."""
        if not isinstance(message, dict):
            return self._error(None, -32600, "Invalid Request")
        if message.get("jsonrpc") != "2.0":
            return self._error(message.get("id"), -32600, "Invalid Request: jsonrpc must be '2.0'")

        method = message.get("method")
        request_id = message.get("id")
        is_notification = "id" not in message
        if not isinstance(method, str):
            return self._error(request_id, -32600, "Invalid Request: missing method")

        if is_notification:
            # notifications/initialized and similar carry no response.
            return None

        try:
            if method == "initialize":
                return self._result(
                    request_id,
                    {
                        "protocolVersion": PROTOCOL_VERSION,
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": SERVER_INFO,
                    },
                )
            if method == "ping":
                return self._result(request_id, {})
            if method == "tools/list":
                return self._result(request_id, {"tools": self.list_tools()})
            if method == "tools/call":
                params = message.get("params") or {}
                if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                    return self._error(request_id, -32602, "Invalid params: tools/call needs a name")
                arguments = params.get("arguments") or {}
                if not isinstance(arguments, dict):
                    return self._error(request_id, -32602, "Invalid params: arguments must be an object")
                payload = await self.call_tool(params["name"], arguments)
                return self._result(
                    request_id,
                    {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": False},
                )
            return self._error(request_id, -32601, f"Method not found: {method}")
        except MCPProtocolError as exc:
            return self._error(request_id, exc.code, exc.message, exc.data)
        except Exception as exc:  # noqa: BLE001 - protocol errors must be framed, not raised
            logger.exception("MCP tool execution failed")
            return self._error(request_id, -32603, "Internal error", str(exc))


async def _stdio_loop() -> None:
    loop = asyncio.get_running_loop()
    while True:
        line = await loop.run_in_executor(None, sys.stdin.readline)
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except ValueError:
            print(json.dumps(mcp_server._error(None, -32700, "Parse error")), flush=True)
            continue

        if isinstance(message, list):
            responses = [
                response
                for response in [await mcp_server.handle_message(item) for item in message]
                if response is not None
            ]
            if responses:
                print(json.dumps(responses), flush=True)
            continue

        response = await mcp_server.handle_message(message)
        if response is not None:
            print(json.dumps(response), flush=True)


def run_stdio() -> None:
    """Serve MCP over stdin/stdout (the stdio transport)."""
    asyncio.run(_stdio_loop())


mcp_server = MCPServer()
