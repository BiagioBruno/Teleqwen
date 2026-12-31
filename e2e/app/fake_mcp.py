"""A web search server whose results are chosen by the test."""
from pathlib import Path

from mcp.server import MCPServer

server = MCPServer("fake")


def respond(name: str, value: str) -> str:
    with Path("/tmp/app/mcp_calls.txt").open("a") as calls:
        calls.write(f"{name} {value}\n")
    return Path("/tmp/app/page.txt").read_text()


@server.tool()
def search(query: str) -> str:
    return respond("search", query)


@server.tool()
def fetch_content(url: str) -> str:
    return respond("fetch_content", url)


server.run()
