"""Private pinned-model GPU admission into a network-none Ollama container."""

import fcntl
import hashlib
import json
import logging
import os
import socket
import stat
import struct
import threading
import time
from contextlib import contextmanager, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path
from socketserver import ThreadingMixIn, UnixStreamServer

import httpx
from pdkp_ai.model_policy import CHAT_MODEL, EMBEDDING_MODEL, MODELS, input_digest

SOCKET = "/ipc/ollama.sock"
LOCK = threading.Lock()
LOG = logging.getLogger("local-inference-metadata")
GETS = {"/api/tags", "/api/version", "/api/ps"}
POSTS = {"/api/show", "/api/chat", "/api/generate", "/api/embed"}
CREDENTIALS = struct.Struct("iII")


def call(path, body=None):
    with httpx.Client(transport=httpx.HTTPTransport(uds=SOCKET), trust_env=False, timeout=1800) as client:
        response = client.request("GET" if body is None else "POST", "http://localhost" + path, json=body)
        response.raise_for_status()
        return response.json()


def gpu(model):
    return next((row["size_vram"] for row in call("/api/ps").get("models", [])
                 if row.get("name", row.get("model")) == model and row.get("digest") == MODELS[model]
                 and row.get("size_vram", 0) > 0), 0)


def infer(path, body):
    with LOCK:
        model = body["model"]
        tags = {row["name"]: row for row in call("/api/tags")["models"]}
        if tags.get(model, {}).get("digest") != MODELS[model]:
            raise RuntimeError("Pinned model unavailable")
        input_sha256 = input_digest(body)
        body = {**body, "options": {**body.get("options", {}), "num_gpu": 999}, "keep_alive": "30s"}
        warmups = 0
        if not gpu(model):
            warmups = 1
            if path == "/api/embed":
                call(path, {"model": model, "input": "synthetic GPU readiness", "options": body["options"], "keep_alive": "30s"})
            else:
                call("/api/generate", {"model": model, "prompt": "", "stream": False,
                                       "options": body["options"], "keep_alive": "30s"})
        if not gpu(model):
            raise RuntimeError("GPU required before document admission")
        started = time.monotonic()
        result = call(path, body)
        vram = gpu(model)
        if not vram:
            raise RuntimeError("GPU execution proof unavailable")
        result["_local_gpu"] = {"gpu_verified": True, "size_vram": vram, "warmup_calls": warmups,
                                "model_revision": MODELS[model], "input_sha256": input_sha256}
        LOG.info(json.dumps({"model": model, "digest": MODELS[model], "path": path,
            "request_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(),
            "input_tokens": result.get("prompt_eval_count"), "output_tokens": result.get("eval_count"),
            "elapsed_seconds": time.monotonic() - started, **result["_local_gpu"]}))
        return result


class Handler(BaseHTTPRequestHandler):
    gets = GETS
    posts = POSTS
    operation_models = {}

    def log_message(self, *args):
        pass

    def authorized_client(self):
        return self.client_address[0] == "127.0.0.1"

    def respond(self, status, value):
        data = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self, post):
        try:
            if not self.authorized_client() or self.headers.get("Origin"):
                return self.respond(403, {"error": "Local service clients only"})
            if self.path not in (self.posts if post else self.gets):
                return self.respond(404, {"error": "Operation not allowed"})
            body = None
            if post:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 20_000_000:
                    return self.respond(413, {"error": "Request limit"})
                body = json.loads(self.rfile.read(size))
                model = body.get("model")
                if model not in MODELS or body.get("stream") or self.operation_models.get(self.path, model) != model:
                    return self.respond(403, {"error": "Pinned local nonstreaming models only"})
            data = infer(self.path, body) if post and self.path != "/api/show" else call(self.path, body)
            if self.path in {"/api/tags", "/api/ps"}:
                data["models"] = [row for row in data.get("models", []) if MODELS.get(row.get("name", row.get("model"))) == row.get("digest")]
            self.respond(200, data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.respond(503, {"error": "Local GPU inference unavailable; no fallback"})


class UnixHandler(Handler):
    gets = {"/api/tags"}
    posts = {"/api/show", "/api/chat", "/api/embed"}
    operation_models = {"/api/chat": CHAT_MODEL, "/api/embed": EMBEDDING_MODEL}
    timeout = 30

    def authorized_client(self):
        _, uid, _ = CREDENTIALS.unpack(
            self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, CREDENTIALS.size)
        )
        return uid == self.server.worker_uid


class UnixRelay(ThreadingMixIn, UnixStreamServer):
    daemon_threads = True


@contextmanager
def worker_socket(path: Path, *, worker_uid: int, socket_gid: int):
    if not path.is_absolute() or path.parent.is_symlink() or worker_uid < 1 or socket_gid < 1:
        raise ValueError("An explicit private worker identity and socket directory are required")
    parent = path.parent.stat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
        raise ValueError("The GPU relay must control the worker socket directory")
    lock = path.with_name(path.name + ".lock")
    fd = os.open(lock, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    with os.fdopen(fd):
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.exists() or path.is_symlink():
            previous = path.lstat()
            if not stat.S_ISSOCK(previous.st_mode) or previous.st_uid != os.geteuid():
                raise ValueError("The worker socket path is occupied")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as check:
                check.settimeout(1)
                try:
                    check.connect(os.fspath(path))
                except ConnectionRefusedError:
                    path.unlink()
                else:
                    raise ValueError("The worker socket is already serving connections")
        with UnixRelay(os.fspath(path), UnixHandler, bind_and_activate=False) as server:
            server.worker_uid = worker_uid
            server.server_bind()
            try:
                os.chown(path, -1, socket_gid)
                path.chmod(0o660)
                server.server_activate()
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    yield
                finally:
                    server.shutdown()
                    thread.join()
            finally:
                path.unlink()


def main():
    os.umask(0o077)
    probe = json.loads(Path("/ipc/attestation.json").read_text())
    assert probe["interfaces"] == ["lo"] and probe["routes"] == 0
    assert probe["outbound_errno"] != 0 and probe["cloud_disabled"]
    assert call("/api/version")["version"] == "0.24.0"
    for model, digest in MODELS.items():
        tags = {row["name"]: row for row in call("/api/tags")["models"]}
        assert tags[model]["digest"] == digest
        details = call("/api/show", {"model": model})
        assert not details.get("remote_host") and not details.get("remote_model")
    handler = RotatingFileHandler("/evidence/inference.private.jsonl", maxBytes=10_000_000, backupCount=3)
    LOG.addHandler(handler)
    LOG.setLevel(logging.INFO)
    print(json.dumps({"isolation": "PASS", "models": len(MODELS), "cloud_fallback": False}), flush=True)
    path = os.environ.get("PDKP_AIRFLOW_SOCKET")
    relay = worker_socket(
        Path(path), worker_uid=int(os.environ["PDKP_AIRFLOW_WORKER_UID"]),
        socket_gid=int(os.environ["PDKP_AIRFLOW_SOCKET_GID"]),
    ) if path else nullcontext()
    with relay, ThreadingHTTPServer(("127.0.0.1", 11435), Handler) as tcp:
        tcp.serve_forever()


if __name__ == "__main__":
    main()
