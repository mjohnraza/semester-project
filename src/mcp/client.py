"""MCP Client interface to invoke local or remote Model Context Protocol tools."""
import logging
from typing import Any, Dict
from src.mcp.server import mcp_server

logger = logging.getLogger("mcp_client")


class MCPClient:
    """Client for discovering and executing MCP tools."""

    async def list_available_tools(self) -> list:
        return mcp_server.list_tools()

    async def execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        return await mcp_server.call_tool(tool_name, arguments)


mcp_client = MCPClient()
