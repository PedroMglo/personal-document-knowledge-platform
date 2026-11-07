"""Loopback, pinned-model GPU admission into a network-none Ollama container."""

import hashlib
import json
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from logging.handlers import RotatingFileHandler
from pathlib import Path

import httpx

SOCKET = "/ipc/ollama.sock"
MODELS = {
    "qwen3:8b": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
    "qwen3-embedding:0.6b": "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d",
}
LOCK = threading.Lock()
LOG = logging.getLogger("local-inference-metadata")
GETS = {"/api/tags", "/api/version", "/api/ps"}
POSTS = {"/api/show", "/api/chat", "/api/generate", "/api/embed"}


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
        result["_local_gpu"] = {"gpu_verified": True, "size_vram": vram, "warmup_calls": warmups}
        LOG.info(json.dumps({"model": model, "digest": MODELS[model], "path": path,
            "request_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(),
            "input_tokens": result.get("prompt_eval_count"), "output_tokens": result.get("eval_count"),
            "elapsed_seconds": time.monotonic() - started, **result["_local_gpu"]}))
        return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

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
            if self.client_address[0] != "127.0.0.1" or self.headers.get("Origin"):
                return self.respond(403, {"error": "Local service clients only"})
            if self.path not in (POSTS if post else GETS):
                return self.respond(404, {"error": "Operation not allowed"})
            body = None
            if post:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 20_000_000:
                    return self.respond(413, {"error": "Request limit"})
                body = json.loads(self.rfile.read(size))
                if body.get("model") not in MODELS or body.get("stream"):
                    return self.respond(403, {"error": "Pinned local nonstreaming models only"})
            data = infer(self.path, body) if post and self.path != "/api/show" else call(self.path, body)
            if self.path in {"/api/tags", "/api/ps"}:
                data["models"] = [row for row in data.get("models", []) if MODELS.get(row.get("name", row.get("model"))) == row.get("digest")]
            self.respond(200, data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.respond(503, {"error": "Local GPU inference unavailable; no fallback"})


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
    ThreadingHTTPServer(("127.0.0.1", 11435), Handler).serve_forever()


if __name__ == "__main__":
    main()
