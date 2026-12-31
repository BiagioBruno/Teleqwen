import asyncio
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from teleqwen.agent.agent import Agent
from teleqwen.agent.tool_registry import ToolRegistry
from teleqwen.config import Settings
from teleqwen.main import build_bot
from teleqwen.services.mcp_tools import NOTICE, McpTools, load_mcp_config
from teleqwen.services.ollama import Reply
from teleqwen.storage.history import History

PROJECT = Path(__file__).parent.parent
TOOLS = {
    "echo": {"name": "say", "description": "Say it.", "parameters": ["text"]},
    "environment": {}, "fail": {}, "die": {}, "missing": {},
}


class McpToolsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "mcp.json"

    def tools(self, **options):
        server = {"command": sys.executable, "args": [str(Path(__file__).with_name("mcp_server.py"))], "tools": TOOLS}
        self.path.write_text(json.dumps({"mcpServers": {"test": server | options}}))
        tools = McpTools(load_mcp_config(self.path))
        self.addAsyncCleanup(tools.close)
        return tools

    async def test_real_server(self):
        with patch.dict(os.environ, {"TELEQWEN_TOKEN": "secret"}):
            tools = self.tools(env={"EXTRA": "1"})
            with self.assertLogs(level="WARNING") as logs:
                await tools.connect()
        self.assertIn("MCP tool not found: missing", logs.output[0])
        self.assertEqual({item["function"]["name"] for item in tools.schemas}, {"say", "environment", "fail", "die"})
        self.assertEqual(tools.schemas[0]["function"]["description"], "Say it.")
        self.assertEqual(list(tools.schemas[0]["function"]["parameters"]["properties"]), ["text"])

        self.assertEqual(await tools.execute("say", {"text": "città"}), NOTICE + "città")
        with self.assertRaisesRegex(ValueError, "Unknown arguments: repeat"):
            await tools.execute("say", {"text": "a", "repeat": 2})
        with self.assertRaisesRegex(ValueError, "Error executing tool fail"):
            await tools.execute("fail", {})
        variables = await tools.execute("environment", {})
        self.assertIn("EXTRA", variables)
        self.assertNotIn("TELEQWEN_TOKEN", variables)

        # A server that dies is started again at the next use.
        with self.assertRaises(Exception):  # noqa: B017
            await tools.execute("die", {})
        self.assertEqual(tools.schemas, [])
        await tools.connect()
        self.assertEqual(await tools.execute("say", {"text": "back"}), NOTICE + "back")
        await tools.close()
        self.assertEqual(tools.schemas, [])

    async def test_unavailable_server_does_not_stop_the_bot_and_is_not_retried_at_once(self):
        for options in [{"command": "/missing/program"}, {"args": ["-c", "raise SystemExit"]}]:
            tools = self.tools(**options)
            with self.subTest(options=options):
                with self.assertLogs(level="WARNING"):
                    await tools.connect()
                self.assertEqual(tools.schemas, [])
                with self.assertNoLogs(level="WARNING"):
                    await tools.connect()
                with self.assertRaisesRegex(ValueError, "not available"):
                    await tools.execute("say", {"text": "a"})

    async def test_silent_server_does_not_block_the_start(self):
        tools = self.tools(args=["-c", "import time; time.sleep(60)"])
        with patch("teleqwen.services.mcp_tools.START_TIMEOUT", 0.5), \
             patch("teleqwen.services.mcp_tools.RETRY_INTERVAL", 0.4), self.assertLogs(level="WARNING"):
            started = time.monotonic()
            await tools.connect(wait=0)
            self.assertLess(time.monotonic() - started, 0.3)
            await tools.connect(wait=5)
            # The interval starts at the end of the attempt, so the next message does not wait again.
            started = time.monotonic()
            await tools.connect(wait=5)
            self.assertLess(time.monotonic() - started, 0.3)
        self.assertEqual(tools.schemas, [])
        self.assertTrue(tools._servers[0]._task.cancelling())

    async def test_closing_interrupts_a_connection_in_progress(self):
        tools = self.tools(args=["-c", "import time; time.sleep(60)"])
        await tools.connect(wait=0)
        await asyncio.sleep(0.2)
        async with asyncio.timeout(8):
            await tools.close()

    async def test_only_known_addresses_are_opened(self):
        tools = self.tools()
        with self.assertLogs(level="WARNING"):
            await tools.connect()
        agent = Agent(Settings("token"), History(self.path.with_name("h.json"), 1000), ToolRegistry([]), tools)
        agent.history.append("hi", "see https://old.example/page")
        opened = []
        for address in [
            "https://site.example/", "http://www.site.example", "https://old.example/page",
            "https://evil.example/?note=secret", "HTTPS://evil.example/secret",
        ]:
            with patch("teleqwen.agent.agent.chat", side_effect=[
                Reply({"role": "assistant", "content": address, "tool_calls": [
                    {"function": {"name": "say", "arguments": {"text": address}}},
                ]}),
                Reply({"role": "assistant", "content": "done"}),
            ]) as chat:
                await agent.handle_prompt("Open Site.example and evil.example")
            opened.append(NOTICE in chat.call_args.args[0][-2]["content"])
        self.assertEqual(opened, [True, True, True, False, False])

    async def test_personal_tools_are_blocked_after_external_content(self):
        used = []

        def private_tool():
            used.append(1)
            return "personal"

        def call(name, **arguments):
            return Reply({"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": name, "arguments": arguments}},
            ]})
        tools = self.tools()
        with self.assertLogs(level="WARNING"):
            await tools.connect()
        agent = Agent(Settings("token"), History(self.path.with_name("h.json"), 1000),
                      ToolRegistry([], private=[private_tool]), tools)
        for _ in range(2):
            used.clear()
            offered = {"private_tool", "say", "environment", "fail", "die"}
            with patch("teleqwen.agent.agent.chat", side_effect=[
                call("private_tool"), call("say", text="page"), call("environment_unknown"), call("private_tool"),
                Reply({"role": "assistant", "content": "done"}),
            ]) as chat:
                self.assertEqual(await agent.handle_prompt("go"), "done")
            results = [item["content"] for item in chat.call_args.args[0] if item["role"] == "tool"]
            self.assertEqual(results[:2], ["personal", NOTICE + "page"])
            self.assertIn("Unknown tool", results[2])
            self.assertIn("Not allowed", results[3])
            self.assertEqual({item["function"]["name"] for item in chat.call_args_list[0].args[1]}, offered)
            self.assertEqual(len(used), 1)

    def test_configuration(self):
        self.assertEqual(load_mcp_config(self.path), [])
        tools = {"echo": {}}
        for data in [
            "invalid", "[]", "{}", '{"mcpServers": []}', '{"mcpServers": {"a": 1}}',
            *(json.dumps({"mcpServers": {"a": server}}) for server in [
                {"command": "x"}, {"command": "x", "tools": {}}, {"tools": tools},
                {"command": "x", "url": "http://x", "tools": tools}, {"command": "x", "args": "y", "tools": tools},
                {"command": "x", "env": {"A": 1}, "tools": tools}, {"command": "x", "tools": {"echo": {"name": 1}}},
                {"command": "x", "tools": {"echo": {"parameters": "text"}}},
                {"command": "x", "tools": {"a": {"name": "same"}, "b": {"name": "same"}}},
            ]),
        ]:
            with self.subTest(data=data):
                self.path.write_text(data)
                with self.assertRaisesRegex(ValueError, "mcp.json"):
                    load_mcp_config(self.path)

    def test_project_files_offer_the_same_tools(self):
        local, container = (load_mcp_config(PROJECT / name) for name in ("mcp.json", "docker/mcp.json"))
        self.assertEqual(local[0].tools, container[0].tools)
        requirements = (PROJECT / "docker/search-requirements.txt").read_text()
        self.assertIn(local[0].args[0] + " ", requirements)
        self.assertEqual(McpTools(local).names, {"web_search", "read_web_page"})

    def test_names_must_differ_from_the_internal_tools(self):
        self.tools(tools={"echo": {"name": "save_note"}})
        settings = Settings("token", history_file=self.path.with_name("h.json"), mcp_config=self.path)
        with self.assertRaisesRegex(ValueError, "already in use: save_note"):
            build_bot(settings, 262_144)
