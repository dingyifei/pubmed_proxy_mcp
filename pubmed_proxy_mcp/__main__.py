"""Entry point for MCP server: python -m pubmed_proxy_mcp"""

from .server import mcp

mcp.run(transport="stdio")
