import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from teleqwen.config import Settings, configured_token, load_settings


class ConfigTests(unittest.TestCase):
    def load(self, **environment):
        with patch.dict(os.environ, environment, clear=True):
            return load_settings(" secret ")

    def test_defaults_and_hidden_token(self):
        settings = self.load()
        self.assertEqual(settings, Settings("secret"))
        self.assertNotIn("secret", repr(settings))
        self.assertIsNone(settings.num_ctx)

    def test_settings_from_environment(self):
        for url in ["http://server:11434/", "http://server:11434/api/chat", "http://server:11434/api/chat/"]:
            with self.subTest(url=url):
                self.assertEqual(self.load(
                    OLLAMA_URL=url, OLLAMA_MODEL="another-model", OLLAMA_NUM_CTX="8192", OLLAMA_NUM_PREDICT="100",
                    TELEQWEN_HISTORY_TOKENS="500", TELEQWEN_REQUEST_TIMEOUT="60", TELEQWEN_HISTORY="custom.json",
                    TELEQWEN_NOTES="notes.json", TELEQWEN_ALLOWED_CHAT_ID="42", TELEQWEN_MCP_CONFIG="servers.json",
                ), Settings("secret", "http://server:11434", "another-model", 8192, 100, 500, 60,
                            Path("custom.json"), Path("notes.json"), 42, Path("servers.json")))

    def test_invalid_numbers_are_rejected(self):
        for name in ["OLLAMA_NUM_CTX", "TELEQWEN_REQUEST_TIMEOUT", "TELEQWEN_ALLOWED_CHAT_ID"]:
            for value in ["", "0", "-1", "1.5", "many"]:
                with self.subTest(name=name, value=value), self.assertRaisesRegex(ValueError, name):
                    self.load(**{name: value})

    def test_invalid_url_and_path_are_rejected(self):
        for url in ["localhost:11434", "http://localhost:abc", "http://[::1", "ftp://server", "http://"]:
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "OLLAMA_URL"):
                self.load(OLLAMA_URL=url)
        with self.assertRaisesRegex(ValueError, "TELEQWEN_NOTES"):
            self.load(TELEQWEN_NOTES="~no-such-user/notes.json")

    def test_empty_token_is_rejected(self):
        with self.assertRaises(ValueError):
            load_settings(" ")

    def test_token_sources(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "token"
            path.write_text("from-file\n")
            path.chmod(0o600)
            both = {"TELEQWEN_TOKEN_FILE": str(path), "TELEQWEN_TOKEN": "from-env"}
            from_env = {"TELEQWEN_TOKEN": "from-env"}
            for environment, expected in [(both, "from-file"), (from_env, "from-env"), ({}, None)]:
                with self.subTest(expected=expected), patch.dict(os.environ, environment, clear=True):
                    self.assertEqual(configured_token(), expected)
            with patch.dict(os.environ, both, clear=True):
                path.chmod(0o640)
                with self.assertRaisesRegex(ValueError, "chmod 600"):
                    configured_token()
                path.chmod(0o600)
                path.write_text(" ")
                with self.assertRaisesRegex(ValueError, "empty"):
                    configured_token()
                path.unlink()
                with self.assertRaises(OSError):
                    configured_token()
