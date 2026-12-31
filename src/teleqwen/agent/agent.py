import asyncio
import json
import logging
import re
from typing import Any

from teleqwen.agent.prompt import SYSTEM_PROMPT
from teleqwen.agent.tool_registry import Notice, ToolRegistry
from teleqwen.config import Settings
from teleqwen.services.mcp_tools import McpTools
from teleqwen.services.ollama import chat
from teleqwen.storage.history import History, estimate_tokens

MAX_ITERATIONS = 5
# Tool results sent to the model for one request, in estimated tokens.
MAX_TOOL_TOKENS = 8_000
# Short results are never cut: they tell the model whether an operation succeeded.
SHORT_RESULT_BYTES = 500
TRUNCATED_REPLY = "\n\n[Reply cut off: length limit reached]"
TRUNCATED_RESULT = "\n[Result cut off: too long]"


def _shorten(text: str, max_tokens: int) -> str:
    data = text.encode("utf-8", errors="replace")
    size = max(SHORT_RESULT_BYTES, max_tokens * 3)
    if len(data) <= size:
        return text
    return data[:size].decode("utf-8", errors="ignore") + TRUNCATED_RESULT


class AgentError(Exception):
    """A failure whose message can be shown to the user."""


def _without_scheme(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url.strip(), flags=re.IGNORECASE).rstrip("/").casefold()


class Agent:
    def __init__(self, settings: Settings, history: History, registry: ToolRegistry, mcp: McpTools):
        self.settings = settings
        self.history = history
        self.registry = registry
        self.mcp = mcp

    async def handle_prompt(self, text: str) -> str:
        try:
            async with asyncio.timeout(self.settings.request_timeout):
                return await self._run(text)
        except TimeoutError as exc:
            raise AgentError("The request took too long. Try again or simplify it.") from exc

    async def _run(self, text: str) -> str:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            *self.history.messages,
            {"role": "user", "content": text},
        ]
        tool_tokens = MAX_TOOL_TOKENS
        external_content = False
        notices: list[str] = []
        # Everything the model may take an address from: not what it writes in this request.
        known = [str(message["content"]) for message in messages[1:]]

        for iteration in range(1, MAX_ITERATIONS + 1):
            # Without tools, the last reply must be an answer based on the results so far.
            last = iteration == MAX_ITERATIONS
            await self.mcp.connect()
            schemas = [] if last else [*self.registry.schemas, *self.mcp.schemas]
            reply = await chat(messages, schemas, self.settings)
            messages.append(reply.message)

            if not reply.message.get("tool_calls"):
                answer: str = "\n\n".join([reply.message["content"], *notices])
                self.history.append(text, answer)
                return answer + TRUNCATED_REPLY if reply.truncated else answer

            if last:
                break
            allow_private = not external_content
            known_text = "\n".join(known).casefold()
            for tool_call in reply.message["tool_calls"]:
                name = tool_call["function"]["name"]
                external_content = external_content or name in self.mcp.names
                result = await self._execute(name, tool_call["function"]["arguments"], allow_private, known_text)
                if isinstance(result, Notice):
                    notices.append(result)
                result = _shorten(result, tool_tokens)
                tool_tokens = max(0, tool_tokens - estimate_tokens(result))
                known.append(result)
                messages.append({"role": "tool", "tool_name": name, "content": result})

        raise AgentError("I could not complete the request in a reasonable number of steps.")

    async def _execute(self, name: str, arguments: dict[str, Any], allow_private: bool, known_text: str) -> str:
        """Run a tool and return text for the model, which can correct its mistakes."""
        logging.info("Executing tool: %s", name)
        if name in self.registry.private and not allow_private:
            # A web page could try to make the model reveal or delete the user's notes.
            return "Not allowed after reading web content. Ask the user to request it in a new message."
        try:
            if name in self.mcp.names:
                # An invented address could carry the user's data to the site of a malicious page.
                for value in arguments.values():
                    if "://" in str(value) and _without_scheme(str(value)) not in known_text:
                        return "Not allowed: use only an address written by the user or found in the results."
                return await self.mcp.execute(name, arguments)
            result = self.registry.execute(name, arguments)
            return result if isinstance(result, str) else json.dumps(result, ensure_ascii=False)
        except Exception as exc:
            # Exception details can contain private text: log only the type.
            logging.error("Tool execution failed: %s (%s)", name, type(exc).__name__)
            return f"Tool execution failed: {exc}"
