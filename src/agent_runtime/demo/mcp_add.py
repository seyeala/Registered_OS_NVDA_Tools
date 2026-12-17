"""Demo stdio MCP server exposing ``add(a, b)``. Run: python -m agent_runtime.demo.mcp_add"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

server = MCPServer("demo-add")


@server.tool()
def add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


if __name__ == "__main__":
    server.run()
