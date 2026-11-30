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
    "appstore_markets": "read:products",
    "appstore_board": "read:products",
    "appstore_term": "read:products",
    "appstore_check": "write:crawl",
    "opportunity_scan": "read:products",
    "ledger_record_claim": "read:products",
    "ledger_pending": "read:products",
    "agent_handoff": "run:recommend",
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
            {
                "name": "opportunity_scan",
                "description": (
                    "Cross-market radar: scan categories across US, Germany, Japan and more "
                    "for underserved app categories and keywords. Returns scored opportunities "
                    "with demand, competition and verdict to guide where to build new products."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "categories": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Candidate themes to scan (e.g. ['health', 'fintech', 'education'])",
                        },
                        "storefronts": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "App Store market codes, default ['us', 'de', 'jp']",
                        },
                        "force": {"type": "boolean", "default": False, "description": "Re-scan even if fresh measurements exist"},
                    },
                    "required": ["categories"],
                },
            },
            {
                "name": "ledger_record_claim",
                "description": (
                    "Record one claim-level proof link (source passage, timestamp, "
                    "verification result, freshness) in the evidence ledger for a claim on a product."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string", "description": "Workflow trace id"},
                        "product_id": {"type": "string", "description": "Product id"},
                        "claim": {"type": "string", "description": "The claim to record"},
                        "verdict": {
                            "type": "string",
                            "description": "supported | conflict | unverified",
                        },
                        "source_url": {"type": "string", "description": "Provenance URL"},
                        "source_title": {"type": "string", "description": "Human-readable source title"},
                        "passage": {"type": "string", "description": "Exact supporting passage"},
                        "excerpt_start": {"type": "integer", "description": "Start offset of the passage"},
                        "excerpt_length": {"type": "integer", "description": "Length of the passage"},
                        "freshness_days": {"type": "number", "description": "Days since the source was captured"},
                    },
                    "required": ["trace_id", "product_id", "claim", "verdict"],
                },
            },
            {
                "name": "ledger_pending",
                "description": (
                    "List unverified claims pending in the evidence ledger, with their "
                    "source passage and freshness so the maintenance job can re-fetch them."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "limit": {"type": "integer", "default": 25},
                        "user_id": {"type": "string", "description": "Owner id (stdio only)"},
                    },
                    "required": [],
                },
            },
            {
                "name": "agent_handoff",
                "description": (
                    "Hand off the workflow to an agent-to-agent protocol: pass the current "
                    "trace and state to another agent (LangGraph -> PydanticAI ADK) and receive "
                    "its result back. One agent runs in LangGraph, the other in Google ADK, "
                    "with the orchestrator mediating between them."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string", "description": "Current workflow trace id"},
                        "target_agent": {
                            "type": "string",
                            "description": "Agent to hand off to (e.g. 'pydantic-ai-adk' / 'langgraph-agent')",
                        },
                        "payload": {
                            "type": "object",
                            "description": "Arbitrary JSON payload to send to the target agent",
                        },
                    },
                    "required": ["trace_id", "target_agent"],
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

        # Cross-market opportunity radar: scan categories across US, Germany,
        # Japan and more for underserved app categories and keywords.
        if name == "opportunity_scan":
            from src.appstore.scoring import STOPWORDS, _SIBLING_WORDS
            from src.appstore.service import appstore_service

            categories = [str(c) for c in arguments.get("categories", []) or []]
            storefronts_raw = arguments.get("storefronts") or ["us", "de", "jp"]
            storefronts = [str(c).lower() for c in storefronts_raw]
            force = bool(arguments.get("force", False))
            if not categories:
                return {"error": "At least one category is required."}
            if not storefronts:
                return {"error": "At least one storefront is required."}
            try:
                result = await appstore_service.scan_opportunities(
                    user_id,
                    categories,
                    storefronts=storefronts,
                    force=force,
                )
                return {
                    "categories": categories,
                    "storefronts": storefronts,
                    "top": result["top"],
                    "by_decision": result["by_decision"],
                    "errors": result["errors"],
                    "latency": result["latency"],
                    "note": result["note"],
                }
            except Exception as exc:
                return {"error": str(exc)}

        # Claim-level proof recording in the evidence ledger.
        if name == "ledger_record_claim":
            from src.evidence.ledger import EvidenceLedger
            ledger = EvidenceLedger(settings.evidence_ledger_db)
            trace_id = str(arguments.get("trace_id", ""))
            claim = str(arguments.get("claim", ""))
            if not claim:
                return {"error": "claim is required"}
            try:
                inserted = ledger.record_claim_proofs(
                    trace_id,
                    {
                        "product": type("P", (), {
                            "id": str(arguments.get("product_id", "")),
                            "name": str(arguments.get("product_title", "unknown"))
                        }),
                        "explanation": claim,
                        "uncertain_claims": [claim],
                        "confidence_level": "High",
                    },
                    [type("L", (), {
                        "claim": claim,
                        "verdict": str(arguments.get("verdict", "unverified")),
                        "source_url": str(arguments.get("source_url", "")),
                        "source_title": str(arguments.get("source_title", "")),
                        "passage": str(arguments.get("passage", "")),
                        "excerpt_start": int(arguments.get("excerpt_start", 0)),
                        "excerpt_length": int(arguments.get("excerpt_length", 0)),
                        "checked_at": None,
                        "freshness_days": arguments.get("freshness_days"),
                        "verification_method": "mcp_tool",
                    })()],
                )
                return {"inserted": inserted, "claim": claim, "verdict": arguments.get("verdict", "unverified")}
            except Exception as exc:
                return {"error": str(exc)}

        # List pending unverified claims in the evidence ledger.
        if name == "ledger_pending":
            from src.evidence.ledger import EvidenceLedger
            ledger = EvidenceLedger(settings.evidence_ledger_db)
            limit = int(arguments.get("limit", 25))
            rows = ledger.pending(int(limit))
            return {"pending": rows}

        # Agent-to-agent protocol handoff: broker control between LangGraph and
        # PydanticAI (Google ADK) agents, or resume a persisted LangGraph thread.
        if name == "agent_handoff":
            from src.agents.orchestrator import orchestrator

            trace_id = str(arguments.get("trace_id", ""))
            target = str(arguments.get("target_agent", ""))
            payload = arguments.get("payload") or {}
            if not trace_id:
                return {"error": "trace_id is required for agent_handoff"}
            if target not in {"langgraph-agent", "pydantic-ai-adk"}:
                return {"error": f"Unknown target_agent '{target}'. Expected 'langgraph-agent' or 'pydantic-ai-adk'."}

            # LangGraph can only be resumed through the orchestrator's persisted
            # thread; the ADK agents live in-process via the PydanticAI Agents SDK.
            if target == "langgraph-agent":
                try:
                    response = await orchestrator.resume_workflow(trace_id)
                    return {
                        "trace_id": trace_id,
                        "from": "langgraph-agent",
                        "status": "resumed",
                        "response": response.model_dump(mode="json") if response else None,
                    }
                except Exception as exc:
                    return {"error": f"LangGraph resume failed: {exc}"}

            # PydanticAI ADK agents run in-process. This tool hands the current
            # workflow state to the best available PydanticAI advisor and returns
            # its structured output. The orchestrator then picks up the result.
            try:
                from src.agents.ai_runtime import (
                    EvidenceAdvisor,
                    RankingAdvisor,
                    RequirementAdvisor,
                    ResearchAdvisor,
                )
                from src.agents.state import AgentState

                advisor_map = {
                    "requirement-advisor": RequirementAdvisor(),
                    "research-advisor": ResearchAdvisor(),
                    "ranking-advisor": RankingAdvisor(),
                    "evidence-advisor": EvidenceAdvisor(),
                }
                advisor_name = payload.get("advisor") or target.split("-")[0]
                advisor = advisor_map.get(advisor_name)
                if advisor is None:
                    return {"error": f"Unknown adk advisor '{advisor_name}'. Choose from {list(advisor_map)}."}

                # Build a deterministic prompt from the current workflow state.
                state = AgentState(
                    trace_id=trace_id,
                    query=UserQuery(raw_query="resumed"),
                    ranked_items=payload.get("ranked_items", []),
                    parsed_intent=payload.get("parsed_intent", {}),
                )
                prompt = await advisor.build_prompt(state)
                output = await advisor.run(prompt, advisor.deps(state))
                return {
                    "trace_id": trace_id,
                    "from": "pydantic-ai-adk",
                    "target": advisor_name,
                    "advisor": advisor_name,
                    "output": output.model_dump(mode="json") if output else None,
                    "note": "ADK agent result; the orchestrator resumes the LangGraph workflow with this as the next stage output.",
                }
            except Exception as exc:
                return {"error": f"ADK advisor failed: {exc}"}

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
