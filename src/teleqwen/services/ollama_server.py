"""Start Ollama when needed and load the model before the bot goes online."""
import json
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from teleqwen.config import Settings
from teleqwen.services.ollama import OllamaError

START_TIMEOUT = 30
STOP_TIMEOUT = 10
LOAD_TIMEOUT = 180
FALLBACK_CONTEXT = 32_768
MIN_CONTEXT = 16_384
# The macOS app does not always install the command-line link.
MACOS_BINARY = Path("/Applications/Ollama.app/Contents/Resources/ollama")


class OllamaServer:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._process: subprocess.Popen[bytes] | None = None
        self._client = httpx.Client(base_url=settings.ollama_url, timeout=10, trust_env=False)

    def start(self) -> int:
        """Make the model ready and return the context size it was loaded with."""
        try:
            if self._is_ready():
                logging.info("Ollama is already running")
            else:
                self._launch()
            return self._load_model(self._context_limit())
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise OllamaError(f"Ollama is not working correctly at {self.settings.ollama_url}.") from exc

    def ensure_running(self) -> None:
        """Start Ollama again if this application started it and it has died."""
        if self._process is not None and self._process.poll() is not None:
            logging.warning("Ollama stopped unexpectedly: starting it again")
            self._signal(self._process, signal.SIGKILL)
            self._launch()

    def stop(self) -> None:
        """Stop Ollama only if this application started it."""
        self._client.close()
        process, self._process = self._process, None
        if process is None:
            return
        logging.info("Stopping Ollama")
        # The whole group: Ollama runs the model in a child process.
        self._signal(process, signal.SIGTERM)
        try:
            process.wait(STOP_TIMEOUT)
        except subprocess.TimeoutExpired:
            self._signal(process, signal.SIGKILL)
            process.wait()

    @staticmethod
    def _signal(process: subprocess.Popen[bytes], number: signal.Signals) -> None:
        try:
            os.killpg(process.pid, number)
        except (ProcessLookupError, PermissionError):
            pass

    def _is_ready(self) -> bool:
        try:
            return self._client.get("/api/version", timeout=2).is_success
        except httpx.HTTPError:
            return False

    def _is_local(self) -> bool:
        url = urlsplit(self.settings.ollama_url)
        return url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")

    def _launch(self) -> None:
        if not self._is_local():
            raise OllamaError(
                f"Ollama is not responding at {self.settings.ollama_url}. Start it on that server."
            )
        binary = shutil.which("ollama")
        if binary is None and MACOS_BINARY.exists():
            binary = str(MACOS_BINARY)
        if binary is None:
            raise OllamaError("Ollama is not installed. Get it from https://ollama.com/download")

        # Ollama does not need the bot's settings, and must not receive its token.
        environment = {key: value for key, value in os.environ.items() if not key.startswith("TELEQWEN_")}
        environment["OLLAMA_HOST"] = self.settings.ollama_url
        with tempfile.NamedTemporaryFile(prefix="teleqwen-ollama-", suffix=".log", delete=False) as log:
            logging.info("Starting Ollama (log: %s)", log.name)
            # A separate session, so Ctrl+C reaches the bot first and it can shut down in order.
            self._process = subprocess.Popen(
                [binary, "serve"], env=environment, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
            )
        deadline = time.monotonic() + START_TIMEOUT
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                break
            if self._is_ready():
                return
            time.sleep(0.25)
        raise OllamaError(f"Ollama did not start. Check the log: {log.name}")

    def _context_limit(self) -> int:
        """Return the largest context to try, downloading the model if it is missing."""
        response = self._show()
        if response.status_code == 404:
            self._pull()
            response = self._show()
        response.raise_for_status()
        info = self._json(response).get("model_info")
        sizes = [
            value for key, value in (info.items() if isinstance(info, dict) else ())
            if key.endswith(".context_length") and type(value) is int and value > 0
        ]
        limit = sizes[0] if sizes else FALLBACK_CONTEXT
        return min(self.settings.num_ctx or limit, limit)

    def _show(self) -> httpx.Response:
        return self._client.post("/api/show", json={"model": self.settings.model})

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise OllamaError("Ollama returned an invalid response.")
        return data

    def _pull(self) -> None:
        model = self.settings.model
        if not self._is_local():
            raise OllamaError(f"Model not available on the server. Run there: ollama pull {model}")
        logging.info("Downloading %s. This happens only once and can take several minutes.", model)
        logged = -1
        with self._client.stream("POST", "/api/pull", json={"model": model}, timeout=300) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except ValueError as exc:
                    raise OllamaError("Ollama returned an invalid response.") from exc
                if event.get("error"):
                    raise OllamaError(f"Could not download {model}: {event['error']}")
                # Ignore small files, which would repeat the progress from 0 to 100%.
                if event.get("total", 0) > 100_000_000:
                    percent = event.get("completed", 0) * 100 // event["total"]
                    if percent // 10 != logged:
                        logged = percent // 10
                        logging.info("Download: %s%%", percent)

    def _load_model(self, num_ctx: int) -> int:
        """Load the model, halving an automatic context that does not fit in memory."""
        while True:
            logging.info("Loading %s with a context of %s tokens", self.settings.model, num_ctx)
            # A request without messages only loads the model.
            try:
                response = self._client.post("/api/chat", timeout=LOAD_TIMEOUT, json={
                    "model": self.settings.model, "messages": [], "stream": False,
                    "options": {"num_ctx": num_ctx},
                })
            except httpx.TimeoutException as exc:
                raise OllamaError(
                    f"{self.settings.model} did not load within {LOAD_TIMEOUT} seconds. "
                    "There may not be enough memory: try a smaller OLLAMA_NUM_CTX."
                ) from exc
            if response.is_success:
                return num_ctx
            if self.settings.num_ctx is not None or response.status_code < 500 or num_ctx // 2 < MIN_CONTEXT:
                raise OllamaError(
                    f"Ollama could not load {self.settings.model} (HTTP {response.status_code}). "
                    "There may not be enough memory: try a smaller OLLAMA_NUM_CTX."
                )
            num_ctx //= 2
