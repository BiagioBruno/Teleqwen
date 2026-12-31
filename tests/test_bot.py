import asyncio
import tempfile
import unittest
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from helpers import make_agent, make_update
from telegram import Chat, Message, Update
from telegram.error import NetworkError
from telegram.ext import Application

from teleqwen.agent.agent import AgentError
from teleqwen.bot.telegram import TelegramBot, split_message, typing
from teleqwen.config import Settings
from teleqwen.services.ollama import OllamaError, Reply
from teleqwen.storage.history import History


class BotTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        settings = Settings("123456:test-token", history_file=Path(temporary.name) / "history.json")
        self.bot = TelegramBot(settings, make_agent(settings))
        self.prompts = []

        def respond(messages, *args):
            self.prompts.append(deepcopy(messages))
            return self.chat.return_value

        self.chat = self.enterContext(patch(
            "teleqwen.agent.agent.chat", new_callable=AsyncMock,
            return_value=Reply({"role": "assistant", "content": "answer"}), side_effect=respond,
        ))

    def update(self, text="hello", chat_id=1):
        return make_update(text, chat_id)

    async def test_message_uses_saved_context_and_saves_answer(self):
        await self.bot.handle_message(self.update("first"), None)
        update = self.update("second")
        await self.bot.handle_message(update, None)
        prompt = self.prompts[-1]
        self.assertEqual([item["content"] for item in prompt[1:]], ["first", "answer", "second"])
        update.message.reply_text.assert_awaited_once_with("answer")
        self.assertEqual(len(History(self.bot.settings.history_file, 1000).messages), 4)

    async def test_other_chat_cannot_use_or_clear_context_after_restart(self):
        await self.bot.handle_message(self.update(), None)
        self.bot = TelegramBot(self.bot.settings, make_agent(self.bot.settings))
        self.chat.reset_mock()
        for text in ["hello", "/clear", "/start", "/create"]:
            update = self.update(text, chat_id=2)
            await self.bot.handle_message(update, None)
            self.assertIn("another private chat", update.message.reply_text.call_args.args[0])
        self.chat.assert_not_awaited()
        self.assertEqual(len(self.bot.history.messages), 2)

    async def test_start_and_clear(self):
        update = self.update("/start")
        await self.bot.handle_message(update, None)
        self.assertIn("/clear", update.message.reply_text.call_args.args[0])
        self.chat.assert_not_awaited()
        await self.bot.handle_message(self.update(), None)
        await self.bot.handle_message(self.update("/clear@Teleqwen"), None)
        self.assertEqual(History(self.bot.settings.history_file, 1000).messages, [])
        await self.bot.handle_message(self.update("again"), None)
        self.assertEqual(len(self.prompts[-1]), 2)

    async def test_failed_generation_does_not_change_context(self):
        await self.bot.handle_message(self.update(), None)
        before = list(self.bot.history.messages)
        self.chat.side_effect = OllamaError("Ollama is unavailable")
        update = self.update("failed")
        with self.assertRaises(OllamaError):
            await self.bot.handle_message(update, None)
        self.assertEqual(list(self.bot.history.messages), before)
        with self.assertLogs(level="ERROR"):
            await self.bot.on_error(update, SimpleNamespace(error=self.chat.side_effect))
        update.message.reply_text.assert_awaited_once_with("Ollama is unavailable")

    async def test_long_unicode_answer_is_delivered_in_safe_parts(self):
        answer = "😀" * 4500 + "hello"
        self.chat.return_value = Reply({"role": "assistant", "content": answer})
        update = self.update()
        await self.bot.handle_message(update, None)
        parts = [call.args[0] for call in update.message.reply_text.call_args_list]
        self.assertEqual("".join(parts), answer)
        self.assertTrue(all(len(part.encode("utf-16-le")) // 2 <= 4096 for part in parts))

    async def test_unknown_commands_send_instructions_without_changing_context(self):
        self.bot.history.append("old question", "old answer")
        before = list(self.bot.history.messages)
        for command in ["/create", "/create@Teleqwen", "/unknown"]:
            with self.subTest(command=command):
                update = self.update(command)
                await self.bot.handle_message(update, None)
                self.assertIn("/clear", update.message.reply_text.call_args.args[0])
                self.assertEqual(list(self.bot.history.messages), before)
        self.chat.assert_not_awaited()

    async def test_delivery_failure_keeps_the_completed_exchange(self):
        update = self.update()
        update.message.reply_text.side_effect = NetworkError("offline")
        with self.assertRaises(NetworkError):
            await self.bot.handle_message(update, None)
        self.assertEqual(len(History(self.bot.settings.history_file, 1000).messages), 2)
        with self.assertLogs(level="ERROR"):
            await self.bot.on_error(update, SimpleNamespace(error=NetworkError("offline")))

    async def test_only_private_text_messages_are_processed_sequentially(self):
        with patch.object(Application, "run_polling", autospec=True) as polling:
            self.bot.run()
        application = polling.call_args.args[0]
        self.assertEqual(application.update_processor.max_concurrent_updates, 1)
        self.assertEqual(polling.call_args.kwargs["allowed_updates"], ["message"])
        self.assertEqual(application.post_init, self.bot._prepare)
        self.assertEqual(application.post_shutdown, self.bot._close)
        self.assertIn(self.bot.on_error, application.error_handlers)
        handler = application.handlers[0][0]
        for kind, expected in [("private", True), ("group", False), ("supergroup", False), ("channel", False)]:
            message = Message(1, datetime.now(UTC), Chat(1, kind), text="hello")
            self.assertEqual(bool(handler.check_update(Update(1, message=message))), expected)
            self.assertFalse(handler.check_update(Update(1, edited_message=message)))
        photo = Message(2, datetime.now(UTC), Chat(1, "private"))
        self.assertFalse(handler.check_update(Update(2, message=photo)))

    async def test_mcp_servers_follow_the_bot(self):
        self.bot.agent.mcp = Mock(connect=AsyncMock(), close=AsyncMock())
        application = SimpleNamespace(bot=SimpleNamespace(set_my_commands=AsyncMock()))
        with patch.object(asyncio.get_running_loop(), "add_signal_handler") as handlers:
            await self.bot._prepare(application)
        self.assertEqual(handlers.call_count, 3)
        self.bot.agent.mcp.connect.assert_awaited_once_with(wait=0)
        await self.bot._close(application)
        self.bot.agent.mcp.close.assert_awaited_once()

    async def test_menu_replaces_old_conversation_commands(self):
        application = SimpleNamespace(bot=SimpleNamespace(set_my_commands=AsyncMock()))
        await self.bot.setup_commands(application)
        commands = application.bot.set_my_commands.call_args.args[0]
        self.assertEqual([command.command for command in commands], ["start", "clear"])

    async def test_only_the_allowed_chat_can_connect(self):
        settings = replace(self.bot.settings, allowed_chat_id=7)
        bot = TelegramBot(settings, make_agent(settings))
        stranger = self.update(chat_id=2)
        await bot.handle_message(stranger, None)
        stranger.message.reply_text.assert_awaited_once_with("This bot is private. Your chat ID is 2.")
        self.assertIsNone(bot.history.chat_id)
        self.chat.assert_not_awaited()
        owner = self.update(chat_id=7)
        await bot.handle_message(owner, None)
        owner.message.reply_text.assert_awaited_once_with("answer")

    async def test_typing_is_repeated_and_always_stopped(self):
        for error in [None, RuntimeError("failed")]:
            chat = SimpleNamespace(send_action=AsyncMock(side_effect=NetworkError("offline")))
            before = asyncio.all_tasks()
            with self.subTest(error=error), patch("teleqwen.bot.telegram.TYPING_INTERVAL", 0.001), \
                 self.assertLogs(level="WARNING"):
                try:
                    async with typing(chat):
                        async with asyncio.timeout(2):
                            while chat.send_action.await_count < 3:
                                await asyncio.sleep(0.001)
                        if error:
                            raise error
                except RuntimeError as caught:
                    self.assertIs(caught, error)
                self.assertEqual(asyncio.all_tasks(), before)

    async def test_stopping_cancels_the_reply_and_skips_waiting_messages(self):
        started = asyncio.Event()

        async def slow(*args):
            started.set()
            await asyncio.sleep(60)
        self.chat.side_effect = slow
        current, waiting = self.update("current"), self.update("waiting")
        task = asyncio.create_task(self.bot.handle_message(current, None))
        await started.wait()
        application = Mock()
        self.bot.stop(application)
        self.bot.stop(application)
        application.stop_running.assert_called_once()
        async with asyncio.timeout(2):
            await task
            await self.bot.handle_message(waiting, None)
        self.assertIn("stopping", current.message.reply_text.call_args.args[0])
        waiting.message.reply_text.assert_not_awaited()
        self.assertEqual(self.bot.history.messages, [])

    async def test_typing_and_ollama_check_precede_the_reply(self):
        self.bot._ensure_ollama = Mock()

        async def slow(*args):
            await asyncio.sleep(0.01)
            return self.chat.return_value
        self.chat.side_effect = slow
        update = self.update()
        await self.bot.handle_message(update, None)
        update.effective_chat.send_action.assert_awaited()
        self.bot._ensure_ollama.assert_called_once()

    async def test_only_known_errors_are_shown(self):
        for error, expected in [
            (AgentError("took too long"), "took too long"),
            (RuntimeError("private details"), "Could not complete the request. Try again."),
        ]:
            update = self.update()
            with self.subTest(error=error), self.assertLogs(level="ERROR"):
                await self.bot.on_error(update, SimpleNamespace(error=error))
                await self.bot.on_error(None, SimpleNamespace(error=error))
            update.message.reply_text.assert_awaited_once_with(expected)

    def test_long_text_is_split_at_natural_breaks(self):
        for text, expected in [
            ("short", ["short"]),
            ("aaaa a\n\nbbb bbb", ["aaaa a\n\n", "bbb bbb"]),
            ("aaaa a\nbbb bbb b", ["aaaa a\n", "bbb bbb b"]),
            ("aa aa. bb bb bb", ["aa aa. ", "bb bb bb"]),
            ("aaa aaa aaa aaa", ["aaa aaa ", "aaa aaa"]),
            ("a" * 25, ["a" * 10, "a" * 10, "a" * 5]),
            ("a\n\n" + "b" * 12, ["a\n\n" + "b" * 7, "b" * 5]),
            ("a" * 10 + " " * 12, ["a" * 10]),
        ]:
            with self.subTest(text=text):
                self.assertEqual(split_message(text, 10), expected)
