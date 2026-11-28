#!/usr/bin/env python3
"""Expose the Cube semantic layer as MCP tools."""

import argparse
import os
from typing import Any

from mcp.server import MCPServer

from cube_api import SemanticQuery, load_cube_query, read_cube_model

mcp = MCPServer("Bakery Cube Tools")


@mcp.tool()
async def inspect_cube_model(cube_names: list[str] | None = None) -> dict[str, Any]:
    """List the Cube models, or inspect the measures, dimensions and segments of some of them."""
    return await read_cube_model(cube_names)


@mcp.tool()
async def run_cube_query(query: SemanticQuery) -> dict[str, Any]:
    """Run a Cube Semantic Query API request using a structured query object."""
    return await load_cube_query(query)


def main() -> None:
    parser = argparse.ArgumentParser(description="Bakery Cube MCP server")
    parser.add_argument("--transport", choices=("stdio", "streamable-http"), default="streamable-http")
    parser.add_argument("--host", default=os.getenv("MCP_SERVER_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("MCP_SERVER_PORT", "8001")))
    args = parser.parse_args()

    if args.transport == "streamable-http":
        mcp.run(transport=args.transport, host=args.host, port=args.port, stateless_http=True, json_response=True)
    else:
        mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
