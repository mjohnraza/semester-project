"""Model Context Protocol (MCP) Server exposing tools for agentic recommendation."""
import json
import logging
from typing import Any, Dict, List, Optional
from src.data.loader import catalog
from src.retrieval.hybrid_retriever import HybridRetriever
from src.models.query import UserQuery
from src.data.crawler import crawler
from src.telemetry.otel_audit import audit_logger

logger = logging.getLogger("mcp_server")


class MCPServer:
    """Standard Model Context Protocol Server providing tool definitions and execution."""

    def __init__(self):
        self.retriever = HybridRetriever()

    def list_tools(self) -> List[Dict[str, Any]]:
        """Return MCP tools specification manifest."""
        return [
            {
                "name": "search_products",
                "description": "Perform hybrid BM25 + dense semantic search over verified digital products.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Natural language query"},
                        "top_k": {"type": "integer", "description": "Number of items to retrieve", "default": 5},
                        "category": {"type": "string", "description": "Optional category filter"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "crawl_product_page",
                "description": "Scrape and extract clean markdown from product URL using Firecrawl or Playwright MCP.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "Target website URL"},
                    },
                    "required": ["url"],
                },
            },
            {
                "name": "rank_recommendations",
                "description": "Rank products matching budget, tech stack, and user constraints.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "prompt": {"type": "string", "description": "User requirement prompt"},
                        "max_budget": {"type": "number", "description": "Maximum monthly budget in USD"},
                    },
                    "required": ["prompt"],
                },
            },
            {
                "name": "verify_product_claims",
                "description": "Cross-reference claimed product features against official documentation.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "product_id": {"type": "string", "description": "Product ID slug"},
                        "claimed_features": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["product_id", "claimed_features"],
                },
            },
            {
                "name": "get_audit_telemetry",
                "description": "Retrieve OpenTelemetry audit trace events for a given trace_id.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "trace_id": {"type": "string", "description": "Trace ID to inspect"},
                    },
                    "required": ["trace_id"],
                },
            },
        ]

    async def call_tool(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Execute an MCP tool call with audit tracing."""
        logger.info(f"MCP CallTool invoked: {name} with args: {arguments}")
        
        if name == "search_products":
            q_text = arguments.get("query", "")
            top_k = int(arguments.get("top_k", 5))
            query = UserQuery(raw_query=q_text, top_k=top_k)
            results = await self.retriever.retrieve(query)
            return {
                "results": [
                    {
                        "id": p.id,
                        "name": p.name,
                        "score": round(score, 4),
                        "pricing": p.pricing.model.value,
                        "url": p.source_url,
                    }
                    for p, score in results
                ]
            }

        elif name == "crawl_product_page":
            url = arguments.get("url", "")
            data = await crawler.scrape_url(url)
            return {"data": data}

        elif name == "rank_recommendations":
            from src.agents.orchestrator import orchestrator
            prompt = arguments.get("prompt", "")
            budget = arguments.get("max_budget")
            query = UserQuery(raw_query=prompt, max_monthly_budget=budget)
            response = await orchestrator.run_workflow(query)
            return response.model_dump(mode="json")

        elif name == "verify_product_claims":
            pid = arguments.get("product_id", "")
            claimed = arguments.get("claimed_features", [])
            product = catalog.get_by_id(pid)
            if not product:
                return {"error": f"Product {pid} not found in catalog", "verified": False}
            
            prod_features_lower = [f.lower() for f in product.features]
            matched = [c for c in claimed if any(c.lower() in pf for pf in prod_features_lower)]
            unverified = [c for c in claimed if c not in matched]

            return {
                "product_id": pid,
                "verified": len(unverified) == 0,
                "matched_features": matched,
                "unverified_features": unverified,
                "source_url": product.source_url,
            }

        elif name == "get_audit_telemetry":
            tid = arguments.get("trace_id", "")
            events = audit_logger.get_events_for_trace(tid)
            return {"trace_id": tid, "events": [e.model_dump(mode="json") for e in events]}

        else:
            raise ValueError(f"Unknown MCP Tool: {name}")


mcp_server = MCPServer()
