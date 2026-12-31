import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from teleqwen.agent.agent import MAX_TOOL_TOKENS
from teleqwen.agent.tools.notes import MAX_RESULTS, Notes
from teleqwen.storage.history import estimate_tokens


class NotesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name) / "data" / "notes.json"
        self.notes = Notes(self.path)

    def search(self, query):
        return self.notes.search_notes(query)["notes"]

    def test_notes_are_saved_and_loaded_from_disk(self):
        note = self.notes.save_note("  Boiler filter replaced on November 15. 🔧  ")
        self.assertEqual(note["text"], "Boiler filter replaced on November 15. 🔧")
        self.assertTrue(note["id"])
        self.assertEqual(json.loads(self.path.read_text()), [note])
        self.assertEqual(self.search(""), [note])

    def test_empty_notes_are_rejected_and_duplicates_are_not_added(self):
        with self.assertRaisesRegex(ValueError, "must not be empty"):
            self.notes.save_note(" \n\t")
        self.assertFalse(self.path.exists())
        note = self.notes.save_note("A saved note")
        self.assertEqual(self.notes.save_note(" A saved note "), note)
        self.assertEqual(self.search(""), [note])

    def test_search_matches_all_keywords_without_case_sensitivity(self):
        boiler = self.notes.save_note("Boiler filter replaced in November")
        other = self.notes.save_note("Car filter replaced in October")
        self.assertEqual(self.search("NOVEMBER boiler"), [boiler])
        self.assertEqual(self.search("filter"), [boiler, other])
        self.assertEqual(self.search("boiler October"), [])
        self.assertEqual(self.search(" \n"), [boiler, other])

    def test_searching_without_notes_does_not_create_a_file(self):
        self.assertEqual(self.search("boiler"), [])
        self.assertFalse(self.path.exists())

    def test_delete_removes_only_the_requested_note(self):
        first = self.notes.save_note("First note")
        second = self.notes.save_note("Second note")
        self.assertEqual(self.notes.delete_note(first["id"], "first"), "Deleted note: First note")
        self.assertEqual(self.search(""), [second])
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "Note not found"):
            self.notes.delete_note(first["id"], "first")
        self.assertEqual(self.path.read_bytes(), before)

    def test_failed_writes_keep_existing_notes(self):
        note = self.notes.save_note("Keep this note")
        before = self.path.read_bytes()
        for operation in [lambda: self.notes.save_note("New note"), lambda: self.notes.delete_note(note["id"], "keep")]:
            for failure in ["write_text", "replace"]:
                with self.subTest(operation=operation, failure=failure):
                    with patch.object(Path, failure, side_effect=OSError("disk error")):
                        with self.assertRaises(OSError):
                            operation()
                    self.assertEqual(self.path.read_bytes(), before)
                    self.assertEqual(self.search(""), [note])

    def test_invalid_notes_file_is_not_overwritten(self):
        self.path.parent.mkdir()
        for content in ["invalid json", "{}", "[{}]", '[{"id": "one", "text": 123}]']:
            with self.subTest(content=content):
                self.path.write_text(content)
                with self.assertRaises(ValueError):
                    self.notes.save_note("New note")
                self.assertEqual(self.path.read_text(), content)

    def test_ids_are_short_and_unique(self):
        with patch("teleqwen.agent.tools.notes.secrets.token_hex", side_effect=["aaaaaa", "aaaaaa", "bbbbbb"]):
            self.notes.save_note("First")
            self.notes.save_note("Second")
        self.assertEqual([note["id"] for note in self.search("")], ["aaaaaa", "bbbbbb"])
        self.assertRegex(self.notes.save_note("Third")["id"], "^[0-9a-f]{6}$")

    def test_notes_with_old_long_ids_still_work(self):
        self.path.parent.mkdir()
        self.path.write_text(json.dumps([{"id": "0" * 32, "text": "Old note"}]))
        self.assertEqual(self.notes.delete_note("0" * 32, "old"), "Deleted note: Old note")

    def test_too_many_results_are_limited_and_reported(self):
        self.path.parent.mkdir()
        saved = [{"id": str(number), "text": f"note {number}"} for number in range(MAX_RESULTS + 5)]
        self.path.write_text(json.dumps(saved))
        self.assertEqual(self.notes.search_notes("note"), {"notes": saved[5:], "older_notes_omitted": 5})
        self.assertEqual(self.notes.search_notes("104"), {"notes": [saved[104]]})

    def test_long_notes_are_limited_by_whole_recent_notes(self):
        self.path.parent.mkdir()
        for filler in ["x" * 1000, "記" * 300]:
            saved = [{"id": str(number), "text": filler + str(number)} for number in range(50)]
            self.path.write_text(json.dumps(saved))
            result = self.notes.search_notes("")
            with self.subTest(filler=filler[0]):
                self.assertGreater(len(result["notes"]), 5)
                self.assertEqual(result["notes"], saved[-len(result["notes"]):])
                self.assertEqual(result["older_notes_omitted"], 50 - len(result["notes"]))
                self.assertLess(estimate_tokens(json.dumps(result, ensure_ascii=False)), MAX_TOOL_TOKENS)

    def test_only_a_note_about_the_subject_is_deleted(self):
        text = "La caldaia è stata controllata, gas ok"
        for subject in ["dentista", "la nota sul dentista", "note", "", "stadio"]:
            note = self.notes.save_note(text)
            with self.subTest(subject=subject), self.assertRaisesRegex(ValueError, "Nothing was deleted"):
                self.notes.delete_note(note["id"], subject)
        for subject in ["CALDAIA", "la nota sulla caldaia", "caldaie", "gas"]:
            note = self.notes.save_note(text)
            with self.subTest(subject=subject):
                self.assertEqual(self.notes.delete_note(note["id"], subject), "Deleted note: " + text)
