import os
import stat
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Settings:
    token: str = field(repr=False)
    ollama_url: str = "http://localhost:11434"
    model: str = "qwen3.5:2b"
    # None means "the largest context the model supports", resolved at startup.
    num_ctx: int | None = None
    num_predict: int = 1024
    # Saved conversation sent with each message. Much smaller than the context
    # window, because reading a long prompt is slow and uses memory.
    history_tokens: int = 16_000
    request_timeout: int = 180
    history_file: Path = Path("data/history.json")
    notes_file: Path = Path("data/notes.json")
    allowed_chat_id: int | None = None
    mcp_config: Path = Path("mcp.json")


def _positive_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    if not value.strip().isdecimal() or int(value) == 0:
        raise ValueError(f"{name} must be a positive integer")
    return int(value)


def _path(name: str, default: Path) -> Path:
    try:
        return Path(os.getenv(name) or default).expanduser()
    except RuntimeError as exc:
        raise ValueError(f"{name} is not a valid path") from exc


def _ollama_url() -> str:
    url = (os.getenv("OLLAMA_URL") or Settings.ollama_url).strip()
    url = url.rstrip("/").removesuffix("/api/chat").rstrip("/")
    try:
        parts = urlsplit(url)
        valid = parts.scheme in ("http", "https") and bool(parts.hostname) and parts.port != 0
    except ValueError:
        valid = False
    if not valid:
        raise ValueError("OLLAMA_URL must look like http://localhost:11434")
    return url


def configured_token() -> str | None:
    """Return the token from a private file or the environment, if configured."""
    if os.getenv("TELEQWEN_TOKEN_FILE"):
        path = _path("TELEQWEN_TOKEN_FILE", Path())
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise ValueError(f"The token file must be private. Run: chmod 600 '{path}'")
        token = path.read_text(encoding="utf-8").strip()
        if not token:
            raise ValueError(f"The token file is empty: {path}")
        return token
    return os.getenv("TELEQWEN_TOKEN") or None


def load_settings(token: str) -> Settings:
    if not token.strip():
        raise ValueError("The Telegram bot token must not be empty")
    return Settings(
        token=token.strip(),
        ollama_url=_ollama_url(),
        model=os.getenv("OLLAMA_MODEL") or Settings.model,
        num_ctx=_positive_int("OLLAMA_NUM_CTX", 0) or None,
        num_predict=_positive_int("OLLAMA_NUM_PREDICT", Settings.num_predict),
        history_tokens=_positive_int("TELEQWEN_HISTORY_TOKENS", Settings.history_tokens),
        request_timeout=_positive_int("TELEQWEN_REQUEST_TIMEOUT", Settings.request_timeout),
        history_file=_path("TELEQWEN_HISTORY", Settings.history_file),
        notes_file=_path("TELEQWEN_NOTES", Settings.notes_file),
        allowed_chat_id=_positive_int("TELEQWEN_ALLOWED_CHAT_ID", 0) or None,
        mcp_config=_path("TELEQWEN_MCP_CONFIG", Settings.mcp_config),
    )
