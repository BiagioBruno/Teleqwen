import getpass
import logging
import signal
import warnings
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from telegram.error import InvalidToken, TelegramError

from teleqwen.agent.agent import MAX_TOOL_TOKENS, Agent
from teleqwen.agent.tool_registry import ToolRegistry
from teleqwen.agent.tools.current_time import current_time
from teleqwen.agent.tools.notes import Notes
from teleqwen.bot.telegram import TelegramBot
from teleqwen.config import Settings, configured_token, load_settings
from teleqwen.services.mcp_tools import McpTools, load_mcp_config
from teleqwen.services.ollama import OllamaError
from teleqwen.services.ollama_server import OllamaServer
from teleqwen.storage.history import History

# Room for the system prompt, the tool descriptions and one Telegram message,
# plus the tool results, in estimated tokens.
RESERVED_TOKENS = 5_000 + MAX_TOOL_TOKENS
LOG_FORMAT = "%(asctime)s %(levelname)s: %(message)s"


class RedactingFormatter(logging.Formatter):
    """Hide the token everywhere in the log and shorten the errors of some libraries."""

    def __init__(self, token: str):
        super().__init__(LOG_FORMAT)
        self._token = token

    def format(self, record: logging.LogRecord) -> str:
        if record.name.startswith(("telegram", "mcp")) and record.exc_info and record.exc_info[0]:
            # Their traces are long and can contain private data.
            message = f"{record.getMessage()} ({record.exc_info[0].__name__})"
            record = logging.makeLogRecord({
                **record.__dict__, "msg": message, "args": None, "exc_info": None, "exc_text": None,
            })
        return super().format(record).replace(self._token, "[token]")


def read_token() -> str:
    if token := configured_token():
        return token
    # Stop reading if the terminal cannot hide the token.
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass("Telegram bot token (hidden): ")


def build_bot(
    settings: Settings, num_ctx: int, ensure_ollama: Callable[[], None] = lambda: None
) -> TelegramBot:
    """Create the application's components. New tools must be listed here."""
    settings = replace(settings, num_ctx=num_ctx)
    available = num_ctx - settings.num_predict - RESERVED_TOKENS
    if available <= 0:
        raise ValueError(
            f"The context is too small: OLLAMA_NUM_CTX must exceed {settings.num_predict + RESERVED_TOKENS}"
        )
    history = History(settings.history_file, min(settings.history_tokens, available))
    allowed = settings.allowed_chat_id
    if allowed is not None and history.chat_id not in (None, allowed):
        raise ValueError(
            f"{settings.history_file} belongs to a different chat than TELEQWEN_ALLOWED_CHAT_ID. "
            "Move the file or correct the ID."
        )
    if allowed is None and history.chat_id is None:
        logging.warning("No chat is connected yet: the first one to write will own the bot")

    notes = Notes(settings.notes_file)
    registry = ToolRegistry([current_time], private=[notes.save_note, notes.search_notes, notes.delete_note])
    mcp = McpTools(load_mcp_config(settings.mcp_config))
    if duplicates := mcp.names & {schema["function"]["name"] for schema in registry.schemas}:
        raise ValueError(f"Tool names already in use: {', '.join(sorted(duplicates))}")
    return TelegramBot(settings, Agent(settings, history, registry, mcp), ensure_ollama)


def _exit_on_signal(number: int, frame: Any) -> None:
    raise SystemExit(0)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    # At INFO level these libraries log URLs, which contain the token, or tool data.
    for name in ("httpx", "httpx2", "mcp"):
        logging.getLogger(name).setLevel(logging.WARNING)
    # Closing the terminal or stopping the service must also stop Ollama.
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, _exit_on_signal)
    logging.info("Starting Teleqwen. Press Ctrl+C to stop.")
    try:
        settings = load_settings(read_token())
        for handler in logging.getLogger().handlers:
            handler.setFormatter(RedactingFormatter(settings.token))
        server = OllamaServer(settings)
        try:
            build_bot(settings, server.start(), server.ensure_running).run()
        finally:
            # A second Ctrl+C must not interrupt the shutdown and leave Ollama running.
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(number, signal.SIG_IGN)
            server.stop()
    except (ValueError, OSError, OllamaError) as exc:
        raise SystemExit(str(exc)) from None
    except InvalidToken:
        raise SystemExit("Telegram rejected the token. Check it with @BotFather.") from None
    except TelegramError as exc:
        # Do not print the details: they can contain the token.
        raise SystemExit(f"Cannot connect to Telegram ({type(exc).__name__}). Check the connection.") from None
    except (EOFError, getpass.GetPassWarning):
        raise SystemExit("Run Teleqwen in an interactive terminal, or set TELEQWEN_TOKEN_FILE.") from None
    except KeyboardInterrupt:
        pass
    logging.info("Teleqwen stopped")


if __name__ == "__main__":
    main()
