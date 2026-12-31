import json
import unittest
from unittest.mock import patch

import httpx

from teleqwen.config import Settings
from teleqwen.services.ollama import OllamaError, Reply, chat


class OllamaTests(unittest.IsolatedAsyncioTestCase):
    async def request(self, handler):
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with patch("teleqwen.services.ollama.httpx.AsyncClient", return_value=client):
            settings = Settings("token", model="test", num_ctx=9000, num_predict=700)
            return await chat([{"role": "user", "content": "hello"}], [], settings)

    async def test_request_and_answer(self):
        def handler(request):
            self.assertEqual(request.url.path, "/api/chat")
            self.assertEqual(json.loads(request.content), {
                "model": "test",
                "messages": [{"role": "user", "content": "hello"}],
                "tools": [],
                "stream": False,
                "think": False,
                "options": {"temperature": 0.3, "presence_penalty": 0, "num_ctx": 9000, "num_predict": 700},
            })
            return httpx.Response(200, json={"message": {"role": "assistant", "content": " answer "}})
        self.assertEqual(await self.request(handler), Reply({"role": "assistant", "content": " answer "}))

    async def test_failures_have_distinct_messages(self):
        for failure, expected in [
            (404, "Model not available. Run: ollama pull test"),
            (500, "Ollama returned an error (HTTP 500)."),
            (httpx.ConnectError("private details"), "Cannot reach Ollama. Check that it is running."),
            (httpx.ReadTimeout("private details"), "Ollama took too long to respond."),
        ]:
            def handler(request):
                if isinstance(failure, Exception):
                    raise failure
                return httpx.Response(failure, text="private details")
            with self.subTest(failure=failure), self.assertRaises(OllamaError) as caught:
                await self.request(handler)
            self.assertEqual(str(caught.exception), expected)

    async def test_truncated_replies(self):
        message = {"role": "assistant", "content": "partial"}
        body = {"message": message, "done_reason": "length"}
        self.assertEqual(await self.request(lambda request: httpx.Response(200, json=body)), Reply(message, True))
        message["tool_calls"] = [{"function": {"name": "save_note", "arguments": {}}}]
        with self.assertRaisesRegex(OllamaError, "cut off"):
            await self.request(lambda request: httpx.Response(200, json=body))

    async def test_invalid_responses(self):
        for body in ["invalid", "[]", "{}", '{"message": null}']:
            with self.subTest(body=body), self.assertRaisesRegex(OllamaError, "invalid response"):
                await self.request(lambda request: httpx.Response(200, text=body))

    async def test_invalid_message_content_and_role(self):
        messages = [
            {"role": "assistant", "content": content}
            for content in ["", " \n\t", 123, True, None, [], {}]
        ]
        messages.extend([
            {"role": "user", "content": "answer"},
            {"content": "answer"},
        ])
        for message in messages:
            with self.subTest(message=message), self.assertRaisesRegex(OllamaError, "invalid response"):
                await self.request(lambda request: httpx.Response(200, json={"message": message}))

    async def test_invalid_tool_calls(self):
        for tool_calls in [
            "invalid", {}, None, [None], [{}], [{"function": None}],
            [{"function": {"name": "current_time"}}],
            [{"function": {"name": "current_time", "arguments": "{}"}}],
            [{"function": {"name": "current_time", "arguments": []}}],
            [{"function": {"name": "", "arguments": {}}}],
            [{"function": {"name": 123, "arguments": {}}}],
        ]:
            message = {"role": "assistant", "content": "answer", "tool_calls": tool_calls}
            with self.subTest(tool_calls=tool_calls), self.assertRaisesRegex(OllamaError, "invalid response"):
                await self.request(lambda request: httpx.Response(200, json={"message": message}))

    async def test_tool_calls_without_text_are_valid(self):
        for content in ["", " \n", None]:
            message = {
                "role": "assistant",
                "tool_calls": [{"function": {"name": "current_time", "arguments": {}}}],
            }
            if content is not None:
                message["content"] = content
            with self.subTest(content=content):
                response = await self.request(lambda request: httpx.Response(200, json={"message": message}))
                self.assertEqual(response, Reply(message))
