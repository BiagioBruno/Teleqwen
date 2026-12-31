import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from teleqwen.config import Settings
from teleqwen.services.ollama import OllamaError
from teleqwen.services.ollama_server import OllamaServer


class OllamaServerTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.enterContext(patch("teleqwen.services.ollama_server.MACOS_BINARY", self.directory / "missing"))
        self.enterContext(patch("teleqwen.services.ollama_server.tempfile.tempdir", str(self.directory)))
        self.running = True
        self.installed = True
        self.memory = 10**9
        self.requests = []
        self.download = [{"status": "pulling"}, {"total": 10**9, "completed": 10**9}, {"status": "success"}]
        self.show = {"model_info": {"qwen3_5.context_length": 262_144}}

    def respond(self, request):
        path = request.url.path
        if not self.running:
            raise httpx.ConnectError("offline")
        body = json.loads(request.content or "{}")
        self.requests.append((path, body))
        if path == "/api/show":
            return httpx.Response(200, json=self.show) if self.installed else httpx.Response(404)
        if path == "/api/pull":
            self.installed = True
            return httpx.Response(200, text="\n".join(json.dumps(event) for event in self.download))
        if path == "/api/chat" and body["options"]["num_ctx"] > self.memory:
            return httpx.Response(500)
        return httpx.Response(200, json={})

    def server(self, **options):
        server = OllamaServer(Settings("secret", **options))
        server._client = httpx.Client(base_url=server.settings.ollama_url, transport=httpx.MockTransport(self.respond))
        self.addCleanup(server.stop)
        return server

    def contexts(self):
        return [body["options"]["num_ctx"] for path, body in self.requests if path == "/api/chat"]

    def install(self, script):
        binary = self.directory / "ollama"
        binary.write_text("#!/bin/sh\n" + script)
        binary.chmod(0o755)
        self.enterContext(patch.dict(os.environ, {
            "PATH": f"{self.directory}:/bin:/usr/bin", "TELEQWEN_TOKEN": "secret",
        }))

    def test_running_server_is_used_and_not_stopped(self):
        with patch("teleqwen.services.ollama_server.subprocess.Popen") as launch, \
             patch("teleqwen.services.ollama_server.os.killpg") as kill:
            server = self.server()
            self.assertEqual(server.start(), 262_144)
            server.stop()
        launch.assert_not_called()
        kill.assert_not_called()
        self.assertEqual(self.contexts(), [262_144])

    def test_configured_context_cannot_exceed_the_model(self):
        self.assertEqual(self.server(num_ctx=16_384).start(), 16_384)
        self.assertEqual(self.server(num_ctx=999_999).start(), 262_144)

    def test_automatic_context_is_halved_until_it_fits(self):
        self.memory = 70_000
        self.assertEqual(self.server().start(), 65_536)
        self.assertEqual(self.contexts(), [262_144, 131_072, 65_536])
        self.requests.clear()
        with self.assertRaisesRegex(OllamaError, "OLLAMA_NUM_CTX"):
            self.server(num_ctx=100_000).start()
        self.assertEqual(self.contexts(), [100_000])
        self.memory = 0
        with self.assertRaisesRegex(OllamaError, "memory"):
            self.server().start()

    def test_missing_context_information_uses_a_safe_value(self):
        for show in [{}, {"model_info": None}, {"model_info": {"x.context_length": "big"}}]:
            self.show = show
            with self.subTest(show=show):
                self.assertEqual(self.server().start(), 32_768)

    def test_missing_model_is_downloaded_once(self):
        self.installed = False
        self.assertEqual(self.server().start(), 262_144)
        self.assertEqual([path for path, _ in self.requests].count("/api/pull"), 1)

    def test_failed_downloads_are_reported(self):
        self.installed = False
        self.download = [{"error": "file does not exist"}]
        with self.assertRaisesRegex(OllamaError, "file does not exist"):
            self.server().start()
        self.installed = False
        with self.assertRaisesRegex(OllamaError, "on the server"):
            self.server(ollama_url="http://remote:11434").start()

    def test_server_that_cannot_be_started(self):
        self.running = False
        with self.assertRaisesRegex(OllamaError, "Start it on that server"):
            self.server(ollama_url="http://remote:11434").start()
        with patch("teleqwen.services.ollama_server.shutil.which", return_value=None), \
             self.assertRaisesRegex(OllamaError, "not installed"):
            self.server().start()
        self.install("exit 1")
        with self.assertRaisesRegex(OllamaError, "did not start"):
            self.server().start()

    def test_started_server_is_stopped_with_its_children(self):
        output = self.directory / "output"
        self.install(f'sleep 60 & echo "$1 $OLLAMA_HOST token=$TELEQWEN_TOKEN $!" > "{output}.tmp"\n'
                     f'mv "{output}.tmp" "{output}"\nwait\n')
        self.running = False
        server = self.server()

        def ready():
            self.running = output.exists()
            return self.running
        with patch.object(server, "_is_ready", side_effect=ready):
            self.assertEqual(server.start(), 262_144)
        command, host, token, child = output.read_text().split()
        self.assertEqual((command, host, token), ("serve", "http://localhost:11434", "token="))
        started = time.monotonic()
        server.stop()
        self.assertLess(time.monotonic() - started, 5)
        for _ in range(100):
            if subprocess.run(["ps", "-p", child, "-o", "stat="], capture_output=True).stdout.strip() in (b"", b"Z"):
                return
            time.sleep(0.02)
        os.kill(int(child), signal.SIGKILL)
        self.fail("The child process is still running")

    def test_server_that_ignores_the_stop_request_is_killed(self):
        ready = self.directory / "ready"
        self.install(f"trap '' TERM\ntouch '{ready}'\nwhile :; do sleep 0.1; done\n")
        server = self.server()
        with patch.object(server, "_is_ready", side_effect=ready.exists):
            server.start()
        process = server._process
        with patch("teleqwen.services.ollama_server.STOP_TIMEOUT", 0.2):
            server.stop()
        self.assertEqual(process.returncode, -signal.SIGKILL)

    def test_dead_server_is_started_again(self):
        self.install("exec sleep 60")
        server = self.server()
        with patch.object(server, "_is_ready", side_effect=[False, True, True]):
            server.start()
            first = server._process
            server.ensure_running()
            self.assertIs(server._process, first)
            first.kill()
            first.wait()
            with self.assertLogs(level="WARNING"):
                server.ensure_running()
        self.assertIsNot(server._process, first)
        self.assertIsNone(server._process.poll())

    def test_external_server_is_never_restarted(self):
        with patch("teleqwen.services.ollama_server.subprocess.Popen") as launch:
            self.server().ensure_running()
        launch.assert_not_called()

    def test_loading_errors(self):
        def respond(request):
            if request.url.path != "/api/chat":
                return self.respond(request)
            attempts.append(request)
            if failure is None:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(failure)
        for failure, message in [(None, "did not load within"), (400, "HTTP 400")]:
            attempts = []
            server = self.server()
            server._client = httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(respond))
            with self.subTest(failure=failure), self.assertRaisesRegex(OllamaError, message):
                server.start()
            self.assertEqual(len(attempts), 1)
