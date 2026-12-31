"""Run the bot and the MCP server with Docker Compose, and Ollama outside Docker.

On a Mac, containers cannot use the GPU: Ollama is much faster outside them.
"""
import getpass
import logging
import os
import signal
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

from teleqwen.config import Settings, load_settings
from teleqwen.main import LOG_FORMAT, read_token
from teleqwen.services.ollama import OllamaError
from teleqwen.services.ollama_server import OllamaServer

STOP_TIMEOUT = 40


def container_environment(settings: Settings) -> dict[str, str]:
    """Pass the token to Compose and translate the address of this computer."""
    url = urlsplit(settings.ollama_url)
    address = settings.ollama_url
    if url.hostname in ("localhost", "127.0.0.1", "::1"):
        address = f"{url.scheme}://host.docker.internal:{url.port or (443 if url.scheme == 'https' else 80)}"
    for name in ("TELEQWEN_HISTORY", "TELEQWEN_NOTES", "TELEQWEN_MCP_CONFIG"):
        if os.getenv(name):
            raise ValueError(f"{name} is not supported with Docker: data is in data/, servers in docker/mcp.json")
    environment = {**os.environ, "TELEQWEN_TOKEN": settings.token, "TELEQWEN_DOCKER_OLLAMA_URL": address}
    environment.pop("TELEQWEN_TOKEN_FILE", None)
    return environment


def run_containers(settings: Settings, server: OllamaServer) -> int:
    environment = container_environment(settings)
    process = subprocess.Popen(
        ["docker", "compose", "up", "--build", "--abort-on-container-exit", "--exit-code-from", "teleqwen"],
        env=environment, start_new_session=True,
    )
    try:
        while True:
            try:
                return process.wait(5)
            except subprocess.TimeoutExpired:
                server.ensure_running()
    finally:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(number, signal.SIG_IGN)
        if process.poll() is None:
            logging.info("Stopping the containers")
            process.terminate()
            try:
                process.wait(STOP_TIMEOUT)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        # Docker keeps the token in the stopped containers: remove them.
        subprocess.run(["docker", "compose", "down"], env=environment, capture_output=True, timeout=STOP_TIMEOUT)


def _exit_on_signal(number: int, frame: object) -> None:
    raise SystemExit(0)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    for number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(number) is not signal.SIG_IGN:
            signal.signal(number, _exit_on_signal)
    code = 0
    try:
        if not Path("compose.yaml").exists():
            raise ValueError("Run this command from the project folder")
        try:
            subprocess.run(["docker", "info"], check=True, capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            raise ValueError("Docker is not running. Open Docker Desktop and try again.") from None
        settings = load_settings(read_token())
        # Created here, or Docker would create it as root on Linux.
        Path("data").mkdir(exist_ok=True)
        server = OllamaServer(settings)
        try:
            server.start()
            code = run_containers(settings, server)
        finally:
            server.stop()
    except (ValueError, OSError, OllamaError) as exc:
        raise SystemExit(str(exc)) from None
    except (EOFError, getpass.GetPassWarning):
        raise SystemExit("Run Teleqwen in an interactive terminal, or set TELEQWEN_TOKEN_FILE.") from None
    except KeyboardInterrupt:
        pass
    raise SystemExit(code)
