"""Product Hunt integration: hunt products and read the official leaderboard.

Data comes from Product Hunt's hosted MCP server (https://mcp.producthunt.com/mcp),
queried over JSON-RPC. No API key is required for public reads like the daily
leaderboard; authenticated calls (your own launches) need a Product Hunt token.
"""

from src.producthunt.client import ProductHuntClient, producthunt_client
from src.producthunt.service import ProductHuntService, producthunt_service

__all__ = [
    "ProductHuntClient",
    "producthunt_client",
    "ProductHuntService",
    "producthunt_service",
]