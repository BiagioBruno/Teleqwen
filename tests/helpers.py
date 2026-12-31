from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from telegram import Update

from teleqwen.main import build_bot


def make_agent(settings):
    """Build an agent with the same components as the application."""
    return build_bot(replace(settings, mcp_config=Path("missing.json")), 262_144).agent


def make_update(text="hello", chat_id=1):
    update = Mock(spec=Update)
    update.message = SimpleNamespace(text=text, reply_text=AsyncMock())
    update.effective_chat = SimpleNamespace(id=chat_id, send_action=AsyncMock())
    return update
