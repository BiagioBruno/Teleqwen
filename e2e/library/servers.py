"""Local stand-ins for Telegram and Ollama."""
import http.server
import json
import ssl
import subprocess
import threading
import time
import urllib.parse
from pathlib import Path

TOKEN = "123456:e2e-secret-token"


def create_certificates(folder: Path) -> bytes:
    """Create a private authority for api.telegram.org and return its public certificate."""
    folder.mkdir(parents=True, exist_ok=True)

    def openssl(*arguments):
        subprocess.run(["openssl", *arguments], cwd=folder, check=True, capture_output=True)
    (folder / "san").write_text(
        "subjectAltName=DNS:api.telegram.org\nbasicConstraints=critical,CA:FALSE\n"
        "keyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nauthorityKeyIdentifier=keyid\n"
    )
    key = ["-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes"]
    openssl("req", "-x509", *key, "-keyout", "ca.key", "-out", "ca.pem", "-days", "2", "-subj", "/CN=Teleqwen e2e",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    openssl("req", *key, "-keyout", "tls.key", "-out", "tls.csr", "-subj", "/CN=api.telegram.org")
    openssl("x509", "-req", "-in", "tls.csr", "-CA", "ca.pem", "-CAkey", "ca.key", "-out", "tls.pem", "-days", "2",
            "-extfile", "san")
    return (folder / "ca.pem").read_bytes()


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # The bot may close a connection while it is stopping.


class Handler(http.server.BaseHTTPRequestHandler):
    owner = None

    def log_message(self, *args):
        pass

    def respond(self, status, body: bytes):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
        status, data = self.owner.handle(self.path, body)
        self.respond(status, data if isinstance(data, bytes) else json.dumps(data).encode())

    do_GET = do_POST


def serve(owner, port, context=None):
    server = Server(("0.0.0.0", port), type("OwnedHandler", (Handler,), {"owner": owner}))
    if context:
        server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    threading.Thread(target=server.serve_forever, daemon=True).start()


class Telegram:
    def __init__(self, folder: Path):
        self.last_id = 0
        self.changed = threading.Condition()
        self.reset()
        self.authority = create_certificates(folder)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(folder / "tls.pem", folder / "tls.key")
        serve(self, 443, context)

    def reset(self):
        self.updates, self.sent, self.typing, self.commands = [], [], 0, []

    def add(self, kind, chat, chat_type, content):
        with self.changed:
            self.last_id += 1
            self.updates.append({"update_id": self.last_id, kind: {
                "message_id": self.last_id, "date": int(time.time()), "chat": {"id": chat, "type": chat_type},
                "from": {"id": chat, "is_bot": False, "first_name": "Test"}, **content,
            }})
            self.changed.notify_all()

    def handle(self, path, body):
        _, bot, method = path.split("/")
        data = {key: values[0] for key, values in urllib.parse.parse_qs(body, keep_blank_values=True).items()}
        if bot != "bot" + TOKEN:
            return 401, {"ok": False, "error_code": 401, "description": "Unauthorized"}
        result = True
        with self.changed:
            if method == "getMe":
                result = {"id": 1, "is_bot": True, "first_name": "Teleqwen", "username": "teleqwen_bot"}
            elif method == "setMyCommands":
                self.commands = [item["command"] for item in json.loads(data["commands"])]
            elif method == "sendChatAction":
                self.typing += data["action"] == "typing"
            elif method == "getUpdates":
                first = int(data.get("offset", 0))
                self.updates = [update for update in self.updates if update["update_id"] >= first]
                if not self.updates:
                    self.changed.wait(0.5)
                allowed = json.loads(data.get("allowed_updates", "[]"))
                result = [item for item in self.updates if not allowed or allowed[0] in item]
            elif method == "sendMessage":
                text = data.get("text", "")
                # The same limits as the real service.
                if not text.strip() or len(text.encode("utf-16-le")) // 2 > 4096:
                    return 400, {"ok": False, "error_code": 400, "description": "Bad Request: invalid text"}
                self.sent.append((int(data["chat_id"]), text))
                self.changed.notify_all()
                chat = {"id": int(data["chat_id"]), "type": "private"}
                result = {"message_id": 1, "date": 1, "chat": chat, "text": text}
        return 200, {"ok": True, "result": result}


class Ollama:
    def __init__(self):
        self.reset()
        serve(self, 11434)

    def reset(self):
        self.replies, self.requests, self.loads, self.pulls = [], [], [], 0
        self.installed, self.pull_works, self.available = True, True, True
        self.context, self.memory = 262_144, 262_144

    def handle(self, path, body):
        if not self.available:
            return 503, {"error": "unavailable"}
        data = json.loads(body or "{}")
        if path == "/api/show":
            if not self.installed:
                return 404, {"error": "model not found"}
            return 200, {"model_info": {"qwen3_5.context_length": self.context}}
        if path == "/api/pull":
            self.pulls += 1
            if not self.pull_works:
                return 200, {"error": "file does not exist"}
            self.installed = True
            return 200, b'{"status":"pulling"}\n{"total":2000000000,"completed":2000000000}\n{"status":"success"}\n'
        if path == "/api/chat":
            if not data["messages"]:
                self.loads.append(data["options"]["num_ctx"])
                return (200, {"done_reason": "load"}) if self.loads[-1] <= self.memory else (500, {"error": "memory"})
            self.requests.append(data)
            if not self.replies:
                return 500, {"error": "the test did not expect this request"}
            reply = self.replies.pop(0)
            time.sleep(reply["delay"])
            return reply["status"], reply["body"]
        return 200, {"version": "test"}
