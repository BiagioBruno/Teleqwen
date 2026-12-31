"""Robot Framework keywords: a Telegram user, a scripted Qwen and control of the bot."""
import base64
import json
import re
import time
import urllib.request
from pathlib import Path

from robot.api import logger
from robot.api.deco import keyword, library
from servers import TOKEN, Ollama, Telegram

APP = "http://app:9000"


@library(scope="GLOBAL", auto_keywords=True)
class TeleqwenLibrary:
    def __init__(self):
        self._telegram = None

    # The application

    def _call(self, action, /, **data):
        request = urllib.request.Request(APP + action, json.dumps(data).encode() if action != "/state" else None)
        with urllib.request.urlopen(request, timeout=40) as response:
            return json.load(response)

    def _wait(self, check, timeout, message):
        deadline = time.monotonic() + float(timeout)
        while time.monotonic() < deadline:
            if (result := check()) not in (None, False):
                return result
            time.sleep(0.05)
        raise AssertionError(message)

    def reset_environment(self):
        """Start every test with no data, no messages and an empty script for Qwen."""
        if self._telegram is None:
            self._telegram, self._ollama = Telegram(Path("/tmp/certificates")), Ollama()
        self._call("/reset")
        self._telegram.reset()
        self._ollama.reset()
        self._read = 0
        self.write_app_file("ca.pem", self._telegram.authority.decode())

    @keyword
    def launch_bot(self, terminal=None, **settings):
        """Launch the bot without waiting. A setting with value NONE is removed."""
        env = {"TELEQWEN_TOKEN": TOKEN, "OLLAMA_URL": "http://robot:11434", "TELEQWEN_MCP_CONFIG": "none.json"}
        env.update(settings)
        self._call("/start", terminal=terminal,
                   env={key: None if value == "NONE" else str(value) for key, value in env.items()})

    @keyword
    def start_bot(self, terminal=None, **settings):
        """Launch the bot and wait until it is connected to Telegram."""
        self.launch_bot(terminal, **settings)

        def started():
            state = self._call("/state")
            if not state["running"]:
                raise AssertionError(f"The bot stopped:\n{state['log']}")
            return "Application started" in state["log"]
        self._wait(started, 60, "The bot did not start")

    def bot_should_refuse_to_start(self, message, **settings):
        """The bot must exit with an error and a clear message, without a Python trace."""
        self.launch_bot(**settings)
        self.bot_should_exit(1)
        self.log_should_contain(message)
        self.log_should_not_contain("Traceback")

    def bot_should_exit(self, code=0, timeout=20):
        state = self._wait(lambda: (item := self._call("/state")) and not item["running"] and item, timeout,
                           "The bot is still running")
        if state["exit_code"] != int(code):
            raise AssertionError(f"Exit code {state['exit_code']} instead of {code}:\n{state['log']}")

    def bot_should_be_running(self):
        assert self._call("/state")["running"], "The bot is not running"

    def stop_bot(self):
        self._call("/stop")

    def send_signal(self, name):
        self._call("/signal", name=name)

    def kill_program(self, program):
        self._call("/kill", program=program)

    def get_log(self):
        return self._call("/state")["log"]

    def log_should_contain(self, text, timeout=5):
        self._wait(lambda: text in self.get_log(), timeout, f"Not found in the log: {text}")

    def log_should_not_contain(self, text):
        assert text not in self.get_log(), f"Found in the log: {text}"

    def token_should_not_be_in_the_log(self):
        self.log_should_not_contain(TOKEN)

    def local_ollama_should_be_running(self):
        self._wait(lambda: self._call("/state")["ollama"], 5, "Ollama is not running")

    def local_ollama_should_not_be_running(self):
        self._wait(lambda: not self._call("/state")["ollama"], 5, "Ollama is still running")

    def write_app_file(self, path, content, mode="600"):
        self._call("/write", path=path, content=base64.b64encode(content.encode()).decode(), mode=mode)

    def read_app_file(self, path):
        data = self._call("/read", path=path)
        assert data, f"File not found: {path}"
        return data["content"]

    def app_file_should_not_exist(self, path):
        assert not self._call("/read", path=path), f"The file exists: {path}"

    def app_file_should_be_private(self, path):
        assert self._call("/read", path=path)["mode"] == "600", f"Other users can read {path}"

    # Data

    def saved_notes(self):
        data = self._call("/read", path="data/notes.json")
        return [note["text"] for note in json.loads(data["content"])] if data else []

    def note_id(self, text):
        notes = json.loads(self.read_app_file("data/notes.json"))
        return next(note["id"] for note in notes if note["text"] == text)

    def save_many_notes(self, count):
        self.write_app_file("data/notes.json", json.dumps(
            [{"id": f"{number:06x}", "text": f"note {number}"} for number in range(int(count))]
        ))

    def saved_history(self):
        """Return the text of all the messages in the saved conversation."""
        return [message["content"] for message in json.loads(self.read_app_file("data/history.json"))["messages"]]

    # Telegram

    def send_message(self, text, chat=1):
        self._telegram.add("message", int(chat), "private", {"text": text})

    def send_group_message(self, text):
        self._telegram.add("message", -5, "group", {"text": text})

    def send_edited_message(self, text, chat=1):
        self._telegram.add("edited_message", int(chat), "private", {"text": text, "edit_date": 1})

    def send_photo(self, chat=1):
        photo = [{"file_id": "a", "file_unique_id": "a", "width": 1, "height": 1}]
        self._telegram.add("message", int(chat), "private", {"photo": photo})

    def wait_for_reply(self, chat=1, timeout=20):
        """Return the next message from the bot, which must be for the given chat."""
        self._wait(lambda: len(self._telegram.sent) > self._read, timeout, "The bot did not reply")
        receiver, text = self._telegram.sent[self._read]
        self._read += 1
        logger.info(f"Reply to {receiver}: {text}")
        assert receiver == int(chat), f"The reply was sent to chat {receiver}"
        return text

    def reply_should_be(self, expected, chat=1, timeout=20):
        text = self.wait_for_reply(chat, timeout)
        assert text == expected, f"The reply was: {text}"

    def reply_should_contain(self, expected, chat=1, timeout=20):
        text = self.wait_for_reply(chat, timeout)
        assert expected in text, f"The reply was: {text}"
        return text

    def there_should_be_no_reply(self, seconds=1.5):
        time.sleep(float(seconds))
        assert len(self._telegram.sent) == self._read, f"Unexpected reply: {self._telegram.sent[self._read:]}"

    def typing_count(self):
        return self._telegram.typing

    def command_menu(self):
        return self._telegram.commands

    # Scripted Qwen

    def _script(self, body, status=200, delay=0.0):
        self._ollama.replies.append({"body": body, "status": int(status), "delay": float(delay)})

    def qwen_will_answer(self, text, delay=0, done_reason="stop"):
        self._script({"message": {"role": "assistant", "content": text}, "done_reason": done_reason}, delay=delay)

    def qwen_will_call(self, tool, **arguments):
        self.qwen_will_make_cut_off_call("stop", tool, **arguments)

    def qwen_will_make_cut_off_call(self, done_reason, tool, **arguments):
        call = {"function": {"name": tool, "arguments": arguments}}
        message = {"role": "assistant", "content": "", "tool_calls": [call]}
        self._script({"message": message, "done_reason": done_reason})

    def qwen_will_fail(self, status):
        self._script({"error": "private details"}, status)

    def qwen_will_return(self, body):
        self._script(body.encode())

    def set_ollama(self, **options):
        for name, value in options.items():
            assert hasattr(self._ollama, name), name
            setattr(self._ollama, name, value)

    def loaded_contexts(self):
        return self._ollama.loads

    def download_count(self):
        return self._ollama.pulls

    def request_count(self):
        return len(self._ollama.requests)

    def last_request(self):
        return self._ollama.requests[-1]

    def context_sent_to_qwen(self):
        """Return the text of the last request, without the system prompt."""
        return [message["content"] for message in self._ollama.requests[-1]["messages"][1:]]

    def tools_offered_to_qwen(self, request=-1):
        return sorted(tool["function"]["name"] for tool in self._ollama.requests[int(request)]["tools"])

    def tool_result(self, position=-1):
        """Return a result received by Qwen in the last request: by default, the most recent."""
        messages = self._ollama.requests[-1]["messages"]
        return [message["content"] for message in messages if message["role"] == "tool"][int(position)]

    def tool_result_should_contain(self, expected, position=-1):
        text = self.tool_result(position)
        assert expected in text, f"The result was: {text}"

    def tool_result_should_match(self, pattern, position=-1):
        text = self.tool_result(position)
        assert re.search(pattern, text), f"The result was: {text}"

    # Web search

    def use_fake_web(self, page):
        """Replace the search server with one that always returns the same page."""
        configuration = json.loads(self.read_app_file("mcp.json"))
        server = configuration["mcpServers"]["web"]
        del server["url"]
        server.update(command="python", args=["/e2e/fake_mcp.py"])
        self.write_app_file("fake.json", json.dumps(configuration))
        self.write_app_file("page.txt", page)

    def web_requests(self):
        data = self._call("/read", path="mcp_calls.txt")
        return data["content"].splitlines() if data else []

    # Real Qwen

    def used_tools(self):
        """Return the tools used so far, read from the bot's log."""
        return re.findall(r"Executing tool: (\w+)", self.get_log())
