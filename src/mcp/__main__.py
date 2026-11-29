"""Entry point for the MCP stdio transport: ``python -m src.mcp``."""
from src.mcp.server import run_stdio

if __name__ == "__main__":
    run_stdio()
