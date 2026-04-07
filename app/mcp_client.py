"""
MCP Client configuration and creation.
Uses MultiServerMCPClient with stdio transport to connect
to the MCP server and discover tools dynamically.
"""

import logging
import os
import sys
from pathlib import Path

from langchain_mcp_adapters.client import MultiServerMCPClient

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

# Resolve the absolute path to mcp_tools.py
_MCP_TOOLS_SCRIPT = str(Path(__file__).parent / "mcp_tools.py")


def get_mcp_client_config() -> dict:
    """Build the MCP server connection config for stdio transport."""
    return {
        "hl_query_processor": {
            "command": sys.executable,
            "args": [_MCP_TOOLS_SCRIPT],
            "transport": "stdio",
            "env": os.environ.copy(),
        }
    }


def create_mcp_client() -> MultiServerMCPClient:
    """Create a MultiServerMCPClient instance configured for the HL query MCP server."""
    config = get_mcp_client_config()
    logger.info(f"Creating MCP client with stdio transport: {config}")
    return MultiServerMCPClient(config)


async def get_mcp_tools() -> list:
    """Create a client and load tools from the MCP server."""
    client = create_mcp_client()
    tools = await client.get_tools()
    logger.info(f"Loaded {len(tools)} tools from MCP server: {[t.name for t in tools]}")
    return tools
