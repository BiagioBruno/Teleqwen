import os
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from teleqwen.config import Settings
from teleqwen.docker_app import container_environment, main, run_containers


class DockerAppTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.directory)
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            self.addCleanup(signal.signal, number, signal.getsignal(number))
        self.enterContext(patch.dict(os.environ, {
            "PATH": f"{self.directory}:/bin:/usr/bin", "TELEQWEN_TOKEN": "secret",
        }))
        self.server = self.enterContext(patch("teleqwen.docker_app.OllamaServer")).return_value

    def docker(self, script):
        path = self.directory / "docker"
        path.write_text('#!/bin/sh\n[ "$1" = info ] && exit ${INFO:-0}\n' + script)
        path.chmod(0o755)
        (self.directory / "compose.yaml").touch()

    def test_environment(self):
        for url, expected in [
            ("http://localhost:11434", "http://host.docker.internal:11434"),
            ("http://127.0.0.1:1234", "http://host.docker.internal:1234"),
            ("https://server", "https://server"),
            ("https://localhost", "https://host.docker.internal:443"),
        ]:
            with self.subTest(url=url), patch.dict(os.environ, {"TELEQWEN_TOKEN_FILE": "/private"}):
                environment = container_environment(Settings("token", ollama_url=url))
                self.assertEqual(environment["TELEQWEN_DOCKER_OLLAMA_URL"], expected)
                self.assertEqual(environment["TELEQWEN_TOKEN"], "token")
                self.assertNotIn("TELEQWEN_TOKEN_FILE", environment)

    def test_ollama_runs_as_long_as_the_containers(self):
        self.docker('echo "$2 $TELEQWEN_TOKEN" >> output; [ "$2" = up ] && exit 3; exit 0')
        with self.assertRaises(SystemExit) as caught:
            main()
        self.assertEqual(caught.exception.code, 3)
        self.assertEqual(Path("output").read_text(), "up secret\ndown secret\n")
        self.assertTrue(Path("data").is_dir())
        self.server.start.assert_called_once()
        self.server.stop.assert_called_once()

    def test_ollama_is_checked_while_the_containers_run(self):
        process = Mock()
        process.wait.side_effect = [subprocess.TimeoutExpired("docker", 5), 0]
        with patch("teleqwen.docker_app.subprocess.Popen", return_value=process), \
             patch("teleqwen.docker_app.subprocess.run"):
            self.assertEqual(run_containers(Settings("token"), self.server), 0)
        self.server.ensure_running.assert_called_once()

    def test_custom_paths_are_refused(self):
        with patch.dict(os.environ, {"TELEQWEN_NOTES": "other.json"}), self.assertRaisesRegex(ValueError, "NOTES"):
            container_environment(Settings("token"))

    def test_docker_must_be_running(self):
        with self.assertRaisesRegex(SystemExit, "project folder"):
            main()
        self.docker("")
        with patch.dict(os.environ, {"INFO": "1"}), self.assertRaisesRegex(SystemExit, "Open Docker Desktop"):
            main()
        self.server.start.assert_not_called()

    def test_containers_are_stopped_in_order(self):
        self.docker("[ \"$2\" = down ] && exit 0\ntrap 'touch stopped; exit 0' TERM\n"
                    "touch started\nwhile :; do sleep 0.05; done")

        def interrupt(timeout):
            while not Path("started").exists():
                pass
            raise KeyboardInterrupt
        real = subprocess.Popen

        def launch(*args, **options):
            process = real(*args, **options)
            wait = process.wait
            process.wait = Mock(side_effect=lambda timeout=None: interrupt(timeout) if timeout == 5 else wait(timeout))
            return process
        with patch("teleqwen.docker_app.subprocess.Popen", side_effect=launch), self.assertRaises(KeyboardInterrupt):
            run_containers(Settings("token"), self.server)
        self.assertTrue(Path("stopped").exists())
