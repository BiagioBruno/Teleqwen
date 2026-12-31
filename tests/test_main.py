import getpass
import io
import logging
import signal
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from telegram.error import InvalidToken

from teleqwen.config import Settings
from teleqwen.main import build_bot, main, read_token
from teleqwen.services.ollama import OllamaError


class MainTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.settings = Settings("secret", history_file=Path(temporary.name) / "history.json",
                                 mcp_config=Path(temporary.name) / "mcp.json")
        self.prompt = self.enterContext(patch("teleqwen.main.getpass.getpass", return_value="secret"))
        self.enterContext(patch("teleqwen.main.configured_token", return_value=None))
        self.load = self.enterContext(patch("teleqwen.main.load_settings", return_value=self.settings))
        self.server = self.enterContext(patch("teleqwen.main.OllamaServer")).return_value
        self.server.start.return_value = 262_144
        self.run_bot = self.enterContext(patch("teleqwen.main.TelegramBot.run"))
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            self.addCleanup(signal.signal, number, signal.getsignal(number))

    def test_token_is_asked_only_if_not_configured(self):
        self.assertEqual(read_token(), "secret")
        self.prompt.assert_called_once_with("Telegram bot token (hidden): ")
        with patch("teleqwen.main.configured_token", return_value="configured"):
            self.assertEqual(read_token(), "configured")
        self.prompt.assert_called_once()

    def test_bot_runs_between_ollama_start_and_stop(self):
        self.run_bot.side_effect = lambda: self.server.stop.assert_not_called()
        main()
        self.load.assert_called_once_with("secret")
        self.server.start.assert_called_once()
        self.run_bot.assert_called_once()
        self.server.stop.assert_called_once()

    def test_ollama_is_stopped_after_any_failure(self):
        for error in [InvalidToken("secret"), RuntimeError(), KeyboardInterrupt(), SystemExit(0)]:
            with self.subTest(error=error):
                self.server.stop.reset_mock()
                self.run_bot.side_effect = error
                try:
                    main()
                except (SystemExit, RuntimeError) as caught:
                    self.assertNotIn("secret", str(caught))
                self.server.stop.assert_called_once()

    def test_bot_does_not_run_without_ollama(self):
        self.server.start.side_effect = OllamaError("not installed")
        with self.assertRaisesRegex(SystemExit, "not installed"):
            main()
        self.run_bot.assert_not_called()
        self.server.stop.assert_called_once()

    def test_unavailable_or_cancelled_prompt_starts_nothing(self):
        for error in [EOFError(), getpass.GetPassWarning(), KeyboardInterrupt()]:
            with self.subTest(error=error):
                self.prompt.side_effect = error
                try:
                    main()
                except SystemExit as caught:
                    self.assertIn("TELEQWEN_TOKEN_FILE", str(caught))
                self.server.start.assert_not_called()

    def test_termination_signals_exit_in_order(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(number=number):
                signal.signal(number, signal.SIG_DFL)
                self.server.stop.reset_mock()
                self.run_bot.side_effect = lambda: signal.raise_signal(number)
                with self.assertRaises(SystemExit) as caught:
                    main()
                # The macOS service restarts only after a failure.
                self.assertEqual(caught.exception.code, 0)
                self.server.stop.assert_called_once()

    def test_repeated_signals_do_not_interrupt_the_shutdown(self):
        finished = []

        def stop():
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.raise_signal(number)
            finished.append(True)
        self.server.stop.side_effect = stop
        main()
        self.assertEqual(finished, [True])

    def test_bot_uses_the_loaded_context(self):
        bot = build_bot(self.settings, 262_144)
        self.assertEqual(bot.settings.num_ctx, 262_144)
        self.assertEqual(bot.history.max_tokens, self.settings.history_tokens)
        self.assertEqual({tool["function"]["name"] for tool in bot.agent.registry.schemas},
                         {"current_time", "save_note", "search_notes", "delete_note"})
        self.assertLess(build_bot(self.settings, 16_384).history.max_tokens, 16_384 - self.settings.num_predict)
        with self.assertRaisesRegex(ValueError, "OLLAMA_NUM_CTX"):
            build_bot(self.settings, 8_192)

    def test_allowed_chat_must_match_the_history(self):
        build_bot(self.settings, 262_144).history.connect(1)
        build_bot(replace(self.settings, allowed_chat_id=1), 262_144)
        with self.assertRaisesRegex(ValueError, "different chat"):
            build_bot(replace(self.settings, allowed_chat_id=2), 262_144)

    def test_token_is_hidden_from_the_application_log(self):
        output = io.StringIO()
        handler = logging.StreamHandler(output)
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)

        def run():
            for name in ["telegram.ext", "mcp.client.stdio", "other"]:
                try:
                    raise InvalidToken("The token `secret` was rejected")
                except InvalidToken:
                    logging.getLogger(name).exception("using %s", "secret")
            logging.getLogger("httpx").info("a URL")
        self.run_bot.side_effect = run
        main()
        text = output.getvalue()
        self.assertNotIn("secret", text)
        self.assertNotIn("a URL", text)
        self.assertEqual(text.count("ERROR: using [token] (InvalidToken)\n"), 2)
        self.assertEqual(text.count("Traceback"), 1)
