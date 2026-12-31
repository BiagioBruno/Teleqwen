import asyncio
import logging
import signal
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from telegram import BotCommand, Chat, Update
from telegram.constants import ChatAction
from telegram.error import TelegramError
from telegram.ext import Application, MessageHandler, filters

from teleqwen.agent.agent import Agent, AgentError
from teleqwen.config import Settings
from teleqwen.services.ollama import OllamaError

# Telegram allows 4096 UTF-16 units and an emoji can take two, so 2000 is always safe.
MESSAGE_LIMIT = 2000
# Telegram hides the indicator after about five seconds.
TYPING_INTERVAL = 4
INSTRUCTIONS = "Send me a message. I remember our recent conversation. Use /clear to reset the context."


def split_message(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """Split text at a paragraph, line, sentence or word, without losing characters."""
    parts = []
    while len(text) > limit:
        cut = limit
        for separators in (("\n\n",), ("\n",), (". ", "! ", "? "), (" ",)):
            end = max(
                index + len(separator) if (index := text.rfind(separator, 0, limit)) >= 0 else 0
                for separator in separators
            )
            # Skip a break that would leave a very short message.
            if end >= limit // 2:
                cut = end
                break
        parts.append(text[:cut])
        text = text[cut:]
    parts.append(text)
    # Telegram rejects messages made only of spaces.
    return [part for part in parts if part.strip()]


@asynccontextmanager
async def typing(chat: Chat) -> AsyncIterator[None]:
    """Show the typing indicator while the reply is being prepared."""
    async def repeat() -> None:
        while True:
            try:
                await chat.send_action(ChatAction.TYPING)
            except TelegramError:
                logging.warning("Could not send the typing indicator")
            await asyncio.sleep(TYPING_INTERVAL)

    task = asyncio.create_task(repeat())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


class TelegramBot:
    def __init__(self, settings: Settings, agent: Agent, ensure_ollama: Callable[[], None] = lambda: None):
        self.settings = settings
        self.history = agent.history
        self.agent = agent
        self._ensure_ollama = ensure_ollama
        self._generation: asyncio.Task[str] | None = None
        self._stopping = False

    async def _prepare(self, application: Any) -> None:
        loop = asyncio.get_running_loop()
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            if signal.getsignal(number) is not signal.SIG_IGN:
                loop.add_signal_handler(number, self.stop, application)
        await self.setup_commands(application)
        # In the background: the first start can include a download.
        await self.agent.mcp.connect(wait=0)

    async def _close(self, application: Any) -> None:
        await self.agent.mcp.close()

    def stop(self, application: Any) -> None:
        """Stop now. By default the library first answers every message received."""
        if self._stopping:
            # A second request would interrupt the library while it is closing.
            return
        self._stopping = True
        if self._generation is not None:
            self._generation.cancel()
        application.stop_running()

    async def setup_commands(self, application: Any) -> None:
        await application.bot.set_my_commands([
            BotCommand("start", "Show instructions"),
            BotCommand("clear", "Clear the context"),
        ])
        logging.info("Connected to Telegram. Starting polling...")

    async def handle_message(self, update: Update, context: Any) -> None:
        message, chat = update.message, update.effective_chat
        if message is None or message.text is None or chat is None:
            return
        if self._stopping:
            logging.warning("Message ignored: the bot is stopping")
            return
        logging.info("Message received")

        allowed = self.settings.allowed_chat_id
        if allowed is not None and chat.id != allowed:
            logging.warning("Message rejected: chat not allowed")
            await message.reply_text(f"This bot is private. Your chat ID is {chat.id}.")
            return
        if not self.history.connect(chat.id):
            logging.warning("Message rejected: another chat is already connected")
            await message.reply_text("This bot is already connected to another private chat.")
            return

        text = message.text.strip()
        command = text.split(maxsplit=1)[0].split("@")[0] if text else ""
        if command == "/clear":
            self.history.clear()
            await message.reply_text("Context cleared. Send a message to start again.")
            return
        if not text or text.startswith("/"):
            await message.reply_text(INSTRUCTIONS)
            return

        self._ensure_ollama()
        self._generation = asyncio.create_task(self.agent.handle_prompt(text))
        try:
            async with typing(chat):
                answer = await self._generation
        except asyncio.CancelledError:
            if not self._stopping:
                raise
            await message.reply_text("The bot is stopping. Send your message again later.")
            return
        finally:
            self._generation = None
        for part in split_message(answer):
            await message.reply_text(part)
        logging.info("Reply sent")

    async def on_error(self, update: object, context: Any) -> None:
        error = context.error
        logging.error("Request failed (%s)", type(error).__name__)
        known = isinstance(error, (OllamaError, AgentError))
        text = str(error) if known else "Could not complete the request. Try again."
        if isinstance(update, Update) and update.message:
            try:
                await update.message.reply_text(text)
            except TelegramError:
                logging.warning("Could not send the error message")

    def run(self) -> None:
        # Process one message at a time, so no locks or busy flags are needed.
        application = (
            Application.builder().token(self.settings.token)
            .post_init(self._prepare).post_shutdown(self._close).build()
        )
        application.add_handler(MessageHandler(
            filters.TEXT & filters.ChatType.PRIVATE & filters.UpdateType.MESSAGE,
            self.handle_message,
        ))
        application.add_error_handler(self.on_error)
        application.run_polling(allowed_updates=["message"], stop_signals=None)
