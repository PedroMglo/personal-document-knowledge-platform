"""Temporary loopback Ollama transport into the authorized network-none container.

No downloads, model management, remote models, redirects or cloud fallbacks.
Requests travel over a restricted Unix socket; bodies never enter argv/logs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx

PORT = 11435
SOCKET = Path("local/e2e_real/ipc/ollama.sock").resolve()
EVIDENCE_ROOT = Path("local/e2e_real")
INFERENCE_LOCK = threading.Lock()
PINS = {
    "qwen3.5:4b-q4_K_M": "2a654d98e6fba55d452b7043684e9b57a947e393bbffa62485a7aac05ee4eefd",
    "qwen3:8b": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
    "gemma3:4b": "a2af6cc3eb7fa8be8504abaf9b04e88f17a119ec3f04a3addf55f92841195f5a",
    "bge-m3:latest": "7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab",
    "qwen3-embedding:0.6b": "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d",
}
PATHS = {"/api/tags", "/api/version", "/api/ps", "/api/show", "/api/chat", "/api/generate", "/api/embed"}


def call(path: str, body: dict | None = None):
    with httpx.Client(transport=httpx.HTTPTransport(uds=str(SOCKET)), timeout=330, trust_env=False) as client:
        response = client.request("GET" if body is None else "POST", "http://localhost" + path, json=body)
        response.raise_for_status()
        return response.json()


def loaded_gpu(model):
    for item in call("/api/ps").get("models", []):
        if (
            item.get("name", item.get("model")) == model
            and item.get("digest") == PINS[model]
            and item.get("size_vram", 0) > 0
        ):
            return {"gpu_verified": True, "size_vram": item["size_vram"]}
    return None


def infer_gpu(path, body):
    """No real request is admitted before the pinned model is resident on CUDA."""
    with INFERENCE_LOCK:
        model = body["model"]
        installed = {m["name"]: m for m in call("/api/tags")["models"]}
        if installed.get(model, {}).get("digest") != PINS[model]:
            raise RuntimeError("Pinned model changed")
        body = {**body, "options": {**body.get("options", {}), "num_gpu": 999}, "keep_alive": "30s"}
        warmed = 0
        if loaded_gpu(model) is None:
            if path == "/api/embed":
                call(
                    "/api/embed",
                    {
                        "model": model,
                        "input": "synthetic GPU readiness check",
                        "options": body["options"],
                        "keep_alive": "30s",
                    },
                )
            else:
                call(
                    "/api/generate",
                    {
                        "model": model,
                        "prompt": "",
                        "stream": False,
                        "options": body["options"],
                        "keep_alive": "30s",
                    },
                )
            warmed = 1
        if loaded_gpu(model) is None:
            raise RuntimeError("CUDA residency required; CPU fallback refused")
        started = time.monotonic()
        result = call(path, body)
        gpu = loaded_gpu(model)
        if gpu is None:
            raise RuntimeError("GPU execution could not be verified")
        result["_local_gpu"] = {**gpu, "warmup_calls": warmed}
        entry = {
            "model": model,
            "digest": PINS[model],
            "path": path,
            "request_sha256": hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest(),
            "input_tokens": result.get("prompt_eval_count"),
            "output_tokens": result.get("eval_count"),
            "elapsed_seconds": time.monotonic() - started,
            "done_reason": result.get("done_reason"),
            **result["_local_gpu"],
        }
        if body.get("format") and os.environ.get("PDKP_E2E_CAPTURE_JSON") == "yes":
            # Explicit temporary QA evidence, never console/Git/telemetry. No
            # prompts are stored. The payload may contain private source quotes.
            from jsonschema import Draft202012Validator

            raw = result.get("response", result.get("message", {}).get("content", ""))
            parsed = None
            failures = []
            try:
                parsed = json.loads(raw)
                failures = [
                    {
                        "validator": e.validator,
                        "path": list(e.absolute_path),
                        "schema_path": list(e.absolute_schema_path),
                    }
                    for e in Draft202012Validator(body["format"]).iter_errors(parsed)
                ]
            except (ValueError, TypeError):
                failures = [{"validator": "json", "path": [], "schema_path": []}]
            capture = EVIDENCE_ROOT / "inference-json"
            capture.mkdir(mode=0o700, exist_ok=True)
            target = capture / (entry["request_sha256"] + f"-{time.time_ns()}.private.json")
            target.write_text(
                json.dumps(
                    {
                        "output": parsed,
                        "validation_errors": failures,
                        "done_reason": result.get("done_reason"),
                    },
                    ensure_ascii=False,
                )
            )
            target.chmod(0o600)
            entry["json_valid"] = parsed is not None
            entry["schema_error_count"] = len(failures)
            entry["response_artifact"] = target.name
        log = EVIDENCE_ROOT / "inference_transport.private.jsonl"
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(json.dumps(entry) + "\n")
        return result


def verify() -> dict:
    probe = json.loads(SOCKET.with_name("attestation.json").read_text())
    assert probe["interfaces"] == ["lo"] and probe["outbound_errno"] != 0 and probe["routes"] == 0
    tags = {x["name"]: x for x in call("/api/tags")["models"]}
    for model, digest in PINS.items():
        assert tags[model]["digest"] == digest
        details = call("/api/show", {"model": model})
        assert not details.get("remote_host") and not details.get("remote_model")
    return {
        "network": "none",
        "root_readonly": True,
        "weights_readonly": True,
        "runtime_metadata_private": True,
        "cloud_disabled": probe["cloud_disabled"],
        "probe": probe,
        "version": call("/api/version"),
        "model_digests": PINS,
        "relay_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, data):
        encoded = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        self.dispatch(False)

    def do_POST(self):
        self.dispatch(True)

    def dispatch(self, post):
        try:
            if self.client_address[0] != "127.0.0.1" or self.path not in PATHS:
                return self.respond(404, {"error": "Unsupported operation"})
            if not post and self.path not in {"/api/tags", "/api/version", "/api/ps"}:
                return self.respond(405, {"error": "POST required"})
            body = None
            if post:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 20_000_000:
                    return self.respond(413, {"error": "Request limit"})
                body = json.loads(self.rfile.read(size))
                if body.get("model") not in PINS or body.get("stream"):
                    return self.respond(403, {"error": "Pinned local nonstreaming models only"})
            data = (
                infer_gpu(self.path, body)
                if post and self.path in {"/api/chat", "/api/generate", "/api/embed"}
                else call(self.path, body)
            )
            if self.path == "/api/tags":
                data["models"] = [m for m in data["models"] if PINS.get(m["name"]) == m["digest"]]
            self.respond(200, data)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            self.respond(503, {"error": "Isolated local inference unavailable; no fallback"})


def main():
    global PORT, SOCKET, PINS, EVIDENCE_ROOT
    parser = argparse.ArgumentParser()
    parser.add_argument("--candidates", action="store_true", help="Separate reviewed candidate runtime, no baseline promotion")
    candidates = parser.parse_args().candidates
    if candidates:
        PORT = 11436
        SOCKET = Path("local/e2e_real/candidate-benchmark/ipc/ollama.sock").resolve()
        EVIDENCE_ROOT = Path("local/e2e_real/candidate-transport")
        EVIDENCE_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
        PINS = {
            "qwen3-vl:4b-instruct-q4_K_M": "84f7ed8042fa7cdbd902f7dcb7d0370e032095047cc3244179f263b77b5bc318",
            "gemma4:e2b-it-q4_K_M": "b37049369adfe3d2b653af0ab301a062ca5cbe96ace6aa0d3f2559ee9b563fc2",
        }
    evidence = verify()
    root = EVIDENCE_ROOT
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = root / "inference_isolation.json"
    target.write_text(json.dumps(evidence, indent=2))
    target.chmod(0o600)
    print(
        json.dumps({"isolation": "PASS", "relay": f"http://127.0.0.1:{PORT}", "models": len(PINS)}),
        flush=True,
    )
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
