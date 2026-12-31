import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from teleqwen.storage.history import History, estimate_tokens

LIMIT = 200


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "data" / "history.json"
        self.history = History(self.path, LIMIT)

    def test_context_and_chat_survive_restart(self):
        self.assertTrue(self.history.connect(123))
        self.history.append("Hello 😀", "Hello!")
        restored = History(self.path, LIMIT)
        self.assertTrue(restored.connect(123))
        self.assertFalse(restored.connect(456))
        self.assertEqual(restored.messages, [
            {"role": "user", "content": "Hello 😀"},
            {"role": "assistant", "content": "Hello!"},
        ])

    def test_old_exchanges_are_dropped_in_bulk(self):
        sizes = []
        for number in range(60):
            self.history.append(str(number), "answer")
            messages = self.history.messages
            sizes.append(len(messages))
            self.assertLessEqual(sum(estimate_tokens(item["content"]) for item in messages), LIMIT)
            self.assertEqual(messages[-2]["content"], str(number))
            self.assertEqual([item["role"] for item in messages], ["user", "assistant"] * (len(messages) // 2))
        # Most messages only extend the prompt, so Ollama can reuse its cache.
        drops = sum(after < before for before, after in zip(sizes, sizes[1:]))
        self.assertGreater(drops, 0)
        self.assertLess(drops, 10)
        self.assertEqual(History(self.path, LIMIT).messages, self.history.messages)

    def test_large_exchanges(self):
        self.history.append("old", "answer")
        self.history.append("x" * 560, "answer")
        self.assertEqual([item["content"] for item in self.history.messages], ["x" * 560, "answer"])
        before = self.path.read_bytes()
        with self.assertLogs(level="WARNING"):
            self.history.append("x" * 4000, "answer")
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.history.messages[-2]["content"], "x" * 560)

    def test_file_is_private(self):
        self.history.connect(1)
        self.path.chmod(0o644)
        self.history.append("question", "answer")
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    def test_lower_limit_applies_to_a_saved_history(self):
        for number in range(10):
            self.history.append(str(number), "answer")
        before = self.path.read_bytes()
        restored = History(self.path, 50)
        self.assertLess(len(restored.messages), 20)
        self.assertEqual(restored.messages[-2]["content"], "9")
        self.assertEqual(self.path.read_bytes(), before)

    def test_clear_removes_context_but_keeps_the_same_chat(self):
        self.history.connect(123)
        self.history.append("question", "answer")
        self.history.clear()
        restored = History(self.path, LIMIT)
        self.assertEqual(restored.messages, [])
        self.assertFalse(restored.connect(456))

    def test_failed_write_keeps_the_previous_file(self):
        self.history.append("saved", "answer")
        before = self.path.read_bytes()
        with patch.object(Path, "replace", side_effect=OSError("disk error")):
            with self.assertRaises(OSError):
                self.history.append("new", "answer")
        self.assertEqual(self.path.read_bytes(), before)

    def test_failed_changes_keep_memory_and_disk_in_sync(self):
        self.history.connect(123)
        for number in range(5):
            self.history.append(str(number), "answer")
        before = self.path.read_bytes()
        prompt = list(self.history.messages)
        for operation in [lambda: self.history.append("failed", "answer"), self.history.clear]:
            for failure in ["write_text", "replace"]:
                with self.subTest(operation=operation, failure=failure):
                    with patch.object(Path, failure, side_effect=OSError("disk error")):
                        with self.assertRaises(OSError):
                            operation()
                    self.assertEqual(self.path.read_bytes(), before)
                    self.assertEqual(list(self.history.messages), prompt)
                    self.assertEqual(self.history.chat_id, 123)
        self.history.append("successful", "answer")
        restored = History(self.path, LIMIT)
        self.assertEqual(restored.messages, self.history.messages)
        self.assertNotIn("failed", [message["content"] for message in restored.messages])

    def test_failed_connection_can_be_retried(self):
        for failure in ["write_text", "replace"]:
            with self.subTest(failure=failure):
                with patch.object(Path, failure, side_effect=OSError("disk error")):
                    with self.assertRaises(OSError):
                        self.history.connect(123)
                self.assertIsNone(self.history.chat_id)
                self.assertFalse(self.path.exists())
        self.assertTrue(self.history.connect(456))
        self.assertEqual(History(self.path, LIMIT).chat_id, 456)

    def test_invalid_file_is_reported_and_not_overwritten(self):
        self.path.parent.mkdir()
        for content in [
            "invalid json", "[]", "null", '{"chat_id": "1"}', '{"chat_id": true}', '{"messages": {}}',
            '{"messages": [{"role": "user", "content": "alone"}]}',
            '{"messages": [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}]}',
            '{"messages": [{"role": "user", "content": 1}, {"role": "assistant", "content": "b"}]}',
            '{"messages": [1, 2]}',
        ]:
            with self.subTest(content=content):
                self.path.write_text(content)
                with self.assertRaisesRegex(ValueError, "Invalid history file: .*history.json"):
                    History(self.path, LIMIT)
                self.assertEqual(self.path.read_text(), content)
