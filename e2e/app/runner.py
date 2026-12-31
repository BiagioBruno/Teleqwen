"""Runs the real bot inside its production container and lets the tests control it over HTTP."""
import base64
import fcntl
import http.server
import json
import os
import pty
import shutil
import signal
import subprocess
import termios
import threading
import time
from pathlib import Path

HOME = Path("/tmp/app")
LOG = Path("/tmp/app.log")
PATH = "/app/.venv/bin:/usr/local/bin:/usr/bin:/bin"


class Bot:
    process = None

    def start(self, env, terminal):
        self.stop()
        LOG.write_bytes(b"")
        environment = {"PATH": f"/e2e/bin:{PATH}", "HOME": "/tmp", "SSL_CERT_FILE": "/tmp/app/ca.pem",
                       "PYTHONUNBUFFERED": "1", "TZ": "Europe/Rome", **env}
        environment = {key: value for key, value in environment.items() if value is not None}
        options = {"cwd": HOME, "env": environment, "start_new_session": True}
        if terminal is None:
            with LOG.open("ab") as log:
                self.process = subprocess.Popen(
                    ["teleqwen"], stdin=subprocess.DEVNULL, stdout=log, stderr=log, **options
                )
            return
        master, slave = pty.openpty()
        self.process = subprocess.Popen(
            ["teleqwen"], stdin=slave, stdout=slave, stderr=slave,
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0), **options,
        )
        os.close(slave)
        threading.Thread(target=self.use_terminal, args=(master, terminal), daemon=True).start()

    @staticmethod
    def use_terminal(master, text):
        """Type the text when the bot asks for it and record everything that appears."""
        typed = False
        while True:
            try:
                data = os.read(master, 4096)
            except OSError:
                return
            if not data:
                return
            with LOG.open("ab") as log:
                log.write(data)
            if not typed and b"hidden" in LOG.read_bytes():
                typed = True
                time.sleep(0.2)
                os.write(master, text.encode() + b"\n")

    def stop(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        for pid in self.programs("/e2e/bin/ollama"):
            os.kill(pid, signal.SIGKILL)

    @staticmethod
    def programs(text):
        found = []
        for path in Path("/proc").glob("[0-9]*/cmdline"):
            try:
                state = path.with_name("stat").read_text().rsplit(")", 1)[1].split()[0]
                if text.encode() in path.read_bytes() and state != "Z":
                    found.append(int(path.parent.name))
            except OSError:
                pass
        return found

    def state(self):
        return {
            "running": self.process is not None and self.process.poll() is None,
            "exit_code": None if self.process is None else self.process.poll(),
            "log": LOG.read_text(errors="replace") if LOG.exists() else "",
            "ollama": self.programs("/e2e/bin/ollama"),
            "mcp": self.programs("fake_mcp.py"),
        }


bot = Bot()


def reset():
    bot.stop()
    shutil.rmtree(HOME, ignore_errors=True)
    HOME.mkdir()
    shutil.copy("/app/mcp.json", HOME / "mcp.json")


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def answer(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.answer(bot.state())

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
        result = {}
        match self.path:
            case "/reset":
                reset()
            case "/start":
                bot.start(data["env"], data["terminal"])
            case "/stop":
                bot.stop()
            case "/signal":
                bot.process.send_signal(signal.Signals[data["name"]])
            case "/kill":
                for pid in bot.programs(data["program"]):
                    os.kill(pid, signal.SIGKILL)
            case "/write":
                path = HOME / data["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(base64.b64decode(data["content"]))
                path.chmod(int(data["mode"], 8))
            case "/read":
                path = HOME / data["path"]
                if path.exists():
                    result = {"content": path.read_text(), "mode": oct(path.stat().st_mode & 0o777)[2:]}
        self.answer(result)


reset()
http.server.ThreadingHTTPServer(("0.0.0.0", 9000), Handler).serve_forever()
