import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from teleqwen.agent.agent import MAX_ITERATIONS, TRUNCATED_REPLY, TRUNCATED_RESULT, Agent, AgentError
from teleqwen.agent.tool_registry import ToolRegistry
from teleqwen.config import Settings
from teleqwen.services.mcp_tools import McpTools
from teleqwen.services.ollama import Reply
from teleqwen.storage.history import History


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.history = History(Path(temporary.name) / "history.json", 1000)

    async def run_tool(self, tool, calls=1):
        """Run a tool through the agent and return the results sent to the model."""
        call = {"function": {"name": tool.__name__, "arguments": {}}}
        replies = [Reply({"role": "assistant", "content": "", "tool_calls": [call] * calls}),
                   Reply({"role": "assistant", "content": "done"})]
        agent = Agent(Settings("token"), self.history, ToolRegistry([tool]), McpTools([]))
        with patch("teleqwen.agent.agent.chat", side_effect=replies) as chat:
            self.assertEqual(await agent.handle_prompt("go"), "done")
        return [item["content"] for item in chat.call_args.args[0] if item["role"] == "tool"]

    async def test_results_are_sent_as_json(self):
        for value, expected in [
            ("plain città", "plain città"),
            ({"text": "città", "done": True}, '{"text": "città", "done": true}'),
            ([1, None], "[1, null]"),
        ]:
            def tool():
                return value
            with self.subTest(value=value):
                self.assertEqual(await self.run_tool(tool), [expected])

    async def test_failed_tools_are_reported_without_logging_details(self):
        def not_serializable():
            return {1, 2}

        def failing():
            raise RuntimeError("private text")
        for tool in [not_serializable, failing]:
            with self.subTest(tool=tool.__name__), self.assertLogs(level="ERROR") as logs:
                self.assertIn("Tool execution failed", (await self.run_tool(tool))[0])
            self.assertNotIn("private text", "".join(logs.output))

    async def test_long_results_share_a_limit_but_short_ones_always_arrive(self):
        sizes = iter([30_000, 30_000, 100])

        def tool():
            return "x" * next(sizes)
        results = await self.run_tool(tool, calls=3)
        self.assertEqual(results, ["x" * 24_000 + TRUNCATED_RESULT, "x" * 500 + TRUNCATED_RESULT, "x" * 100])

    async def test_tool_arguments_are_not_logged(self):
        def tool(text: str):
            return text
        agent = Agent(Settings("token"), self.history, ToolRegistry([tool]), McpTools([]))
        call = {"function": {"name": "tool", "arguments": {"text": "private text"}}}
        with patch("teleqwen.agent.agent.chat", side_effect=[
            Reply({"role": "assistant", "content": "", "tool_calls": [call]}),
            Reply({"role": "assistant", "content": "private text"}),
        ]), self.assertLogs(level="INFO") as logs:
            await agent.handle_prompt("private text")
        self.assertNotIn("private text", "".join(logs.output))

    async def test_truncated_reply_is_marked_but_saved_clean(self):
        agent = Agent(Settings("token"), self.history, ToolRegistry([]), McpTools([]))
        with patch("teleqwen.agent.agent.chat", return_value=Reply({"role": "assistant", "content": "part"}, True)):
            self.assertEqual(await agent.handle_prompt("go"), "part" + TRUNCATED_REPLY)
        self.assertEqual(self.history.messages[-1]["content"], "part")

    async def test_time_and_step_limits_keep_the_history(self):
        executed = []

        def tool():
            executed.append(1)

        async def slow(*args):
            await asyncio.sleep(10)
        looping = Reply({"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "tool", "arguments": {}}},
        ]})
        for options, message, calls in [
            ({"side_effect": slow}, "too long", 1),
            ({"return_value": looping}, "number of steps", MAX_ITERATIONS),
        ]:
            agent = Agent(Settings("token", request_timeout=0.05), self.history, ToolRegistry([tool]), McpTools([]))
            with self.subTest(message=message), patch("teleqwen.agent.agent.chat", **options) as chat:
                with self.assertRaisesRegex(AgentError, message):
                    await agent.handle_prompt("go")
                self.assertEqual(chat.call_count, calls)
                self.assertEqual(self.history.messages, [])
        # The last call offers no tools, so nothing runs without the model seeing the result.
        self.assertEqual(chat.call_args.args[1], [])
        self.assertEqual(len(executed), MAX_ITERATIONS - 1)
