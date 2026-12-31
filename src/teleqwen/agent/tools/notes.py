import json
import logging
import re
import secrets
from pathlib import Path
from typing import Any

from teleqwen.agent.tool_registry import Notice
from teleqwen.storage.history import estimate_tokens
from teleqwen.storage.json_file import write_json_atomic

MAX_RESULTS = 100
# Below the agent's limit, so a long list is shortened by whole notes and stays valid JSON.
MAX_RESULTS_TOKENS = 6_000


def _is_about(text: str, subject: str) -> bool:
    """Check that the text has a word of the subject, ignoring different endings."""
    words = [word for word in re.findall(r"\w+", subject.casefold()) if word not in ("nota", "note", "notes")]
    # Short words, such as articles, count only if there is nothing else.
    words = [word for word in words if len(word) > 3] or words
    return any(
        found == word or (len(word) > 3 and found.startswith(word[:5]))
        for found in re.findall(r"\w+", text.casefold()) for word in words
    )


class Notes:
    """Persistent notes. The public methods are the tools offered to the model."""

    def __init__(self, path: Path):
        self._path = path

    def _load(self) -> list[dict[str, str]]:
        notes = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else []
        if not isinstance(notes, list) or any(
            not isinstance(note, dict)
            or not isinstance(note.get("id"), str)
            or not isinstance(note.get("text"), str)
            for note in notes
        ):
            raise ValueError("Invalid notes file")
        return notes

    def save_note(self, text: str) -> dict[str, str]:
        """Save a persistent note when the user asks to remember something.

        Args:
            text: The information to remember.
        """
        text = text.strip()
        if not text:
            raise ValueError("Note text must not be empty")
        notes = self._load()
        for note in notes:
            if note["text"] == text:
                return note
        # Short IDs are easier for a small model to copy without mistakes.
        used = {note["id"] for note in notes}
        while (note_id := secrets.token_hex(3)) in used:
            pass
        note = {"id": note_id, "text": text}
        write_json_atomic(self._path, [*notes, note])
        logging.info("Note saved")
        return note

    def search_notes(self, query: str) -> dict[str, Any]:
        """Search notes by case-insensitive keywords. Use an empty query to list all notes.

        Args:
            query: Keywords that must all appear in the note, or an empty string.
        """
        terms = query.casefold().split()
        found = [
            note for note in self._load()
            if all(term in note["text"].casefold() for term in terms)
        ]
        # Prefer the most recent notes.
        shown: list[dict[str, str]] = []
        tokens = 0
        for note in reversed(found[-MAX_RESULTS:]):
            tokens += estimate_tokens(json.dumps(note, ensure_ascii=False))
            if shown and tokens > MAX_RESULTS_TOKENS:
                break
            shown.insert(0, note)
        result: dict[str, Any] = {"notes": shown}
        if len(found) > len(shown):
            result["older_notes_omitted"] = len(found) - len(shown)
        return result

    def delete_note(self, note_id: str, subject: str) -> str:
        """Delete a note requested by the user, using its ID from search_notes.

        Args:
            note_id: The exact ID of the note to delete.
            subject: What the note to delete is about, in the user's own words.
        """
        notes = self._load()
        deleted = next((note for note in notes if note["id"] == note_id), None)
        if deleted is None:
            raise ValueError("Note not found")
        # When the requested note does not exist, a small model often picks another one.
        if not _is_about(deleted["text"], subject):
            raise ValueError(
                f"This note is not about '{subject}'. Nothing was deleted: tell the user that the note was not found."
            )
        write_json_atomic(self._path, [note for note in notes if note is not deleted])
        logging.info("Note deleted")
        return Notice(f"Deleted note: {deleted['text']}")
