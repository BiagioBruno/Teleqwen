"""A small MCP server used by the tests as a real separate process."""
import os

from mcp.server import MCPServer

server = MCPServer("test")


@server.tool()
def echo(text: str, repeat: int = 1) -> str:
    """Repeat a text."""
    return text * repeat


@server.tool()
def environment() -> str:
    return " ".join(os.environ)


@server.tool()
def fail() -> str:
    raise ValueError("a failure")


@server.tool()
def die() -> str:
    os._exit(1)


if __name__ == "__main__":
    server.run()
