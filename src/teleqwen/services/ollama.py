import logging
from dataclasses import dataclass
from typing import Any

import httpx

from teleqwen.config import Settings

# Qwen's defaults (1 and 1.5) favour variety: with them it added invented details to search results.
SAMPLING = {"temperature": 0.3, "presence_penalty": 0}


class OllamaError(Exception):
    """A failure whose message can be shown to the user."""


@dataclass(frozen=True)
class Reply:
    message: dict[str, Any]
    truncated: bool = False


async def chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]], settings: Settings) -> Reply:
    options = {**SAMPLING, "num_predict": settings.num_predict}
    if settings.num_ctx is not None:
        options["num_ctx"] = settings.num_ctx
    try:
        timeout = httpx.Timeout(settings.request_timeout, connect=10)
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            response = await client.post(f"{settings.ollama_url}/api/chat", json={
                "model": settings.model,
                "messages": messages,
                "tools": tools,
                "stream": False,
                "think": False,
                "options": options,
            })
            response.raise_for_status()
        body = response.json()
        message = body["message"]
        _validate(message)
    except httpx.TimeoutException as exc:
        raise OllamaError("Ollama took too long to respond.") from exc
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if status == 404:
            raise OllamaError(f"Model not available. Run: ollama pull {settings.model}") from exc
        raise OllamaError(f"Ollama returned an error (HTTP {status}).") from exc
    except httpx.HTTPError as exc:
        raise OllamaError("Cannot reach Ollama. Check that it is running.") from exc
    except (ValueError, KeyError, TypeError) as exc:
        raise OllamaError("Ollama returned an empty or invalid response.") from exc

    truncated = body.get("done_reason") == "length"
    if truncated and message.get("tool_calls"):
        # The arguments may be incomplete: do not run them.
        raise OllamaError("The model's reply was cut off. Try a shorter request.")
    logging.info(
        "Ollama response received (prompt tokens: %s, reply tokens: %s)",
        body.get("prompt_eval_count"), body.get("eval_count"),
    )
    return Reply(message, truncated)


def _validate(message: Any) -> None:
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise ValueError("Invalid message")
    content = message.get("content", "")
    tool_calls = message.get("tool_calls", [])
    if not isinstance(content, str) or not isinstance(tool_calls, list):
        raise ValueError("Invalid content or tool calls")
    if not content.strip() and not tool_calls:
        raise ValueError("Empty response")
    for tool_call in tool_calls:
        function = tool_call.get("function") if isinstance(tool_call, dict) else None
        if not isinstance(function, dict):
            raise ValueError("Invalid tool function")
        name = function.get("name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Invalid tool name")
        if not isinstance(function.get("arguments"), dict):
            raise ValueError("Invalid tool arguments")
