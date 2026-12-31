import json
import logging
from pathlib import Path
from typing import Any

from teleqwen.storage.json_file import write_json_atomic


def estimate_tokens(text: str) -> int:
    """Estimate tokens on the high side: about one every three UTF-8 bytes."""
    return len(text.encode("utf-8", errors="replace")) // 3 + 4


def _size(messages: list[dict[str, str]]) -> int:
    return sum(estimate_tokens(message["content"]) for message in messages)


def _is_valid(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    chat_id = data.get("chat_id")
    messages = data.get("messages", [])
    return (
        (chat_id is None or type(chat_id) is int)
        and isinstance(messages, list)
        and len(messages) % 2 == 0
        and all(
            isinstance(message, dict)
            and message.get("role") == ("assistant" if index % 2 else "user")
            and isinstance(message.get("content"), str)
            for index, message in enumerate(messages)
        )
    )


class History:
    """The connected chat and its recent question-and-answer exchanges."""

    def __init__(self, path: Path, max_tokens: int):
        self.path = path
        self.max_tokens = max_tokens
        try:
            data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except ValueError as exc:
            raise ValueError(f"Invalid history file: {path}") from exc
        if not _is_valid(data):
            raise ValueError(f"Invalid history file: {path}")
        self.chat_id: int | None = data.get("chat_id")
        self.messages: list[dict[str, str]] = self._fit(data.get("messages", []))
        logging.info("History ready: %s messages", len(self.messages))

    def _fit(self, messages: list[dict[str, str]]) -> list[dict[str, str]]:
        if _size(messages) <= self.max_tokens:
            return messages
        # Drop old exchanges in bulk, down to half the limit. Dropping one at every
        # message would change the start of the prompt each time, and Ollama would
        # have to read the whole conversation again instead of using its cache.
        while len(messages) > 2 and _size(messages) > self.max_tokens // 2:
            messages = messages[2:]
        return messages if _size(messages) <= self.max_tokens else []

    def connect(self, chat_id: int) -> bool:
        if self.chat_id is None:
            self._save(chat_id, self.messages)
            logging.info("Private chat connected")
        return self.chat_id == chat_id

    def append(self, text: str, answer: str) -> None:
        exchange = [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        if _size(exchange) > self.max_tokens:
            logging.warning("The last exchange is too long to be saved: keeping the previous ones")
            return
        self._save(self.chat_id, self._fit([*self.messages, *exchange]))

    def clear(self) -> None:
        self._save(self.chat_id, [])
        logging.info("Context cleared")

    def _save(self, chat_id: int | None, messages: list[dict[str, str]]) -> None:
        write_json_atomic(self.path, {"chat_id": chat_id, "messages": messages})
        # Change the state in memory only after the file is safely written.
        self.chat_id = chat_id
        self.messages = messages
