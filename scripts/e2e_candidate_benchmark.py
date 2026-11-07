"""Compare downloaded candidates on the unchanged, synthetic-only evaluation.

Inference uses a restricted Unix socket into a network-none GPU runtime. No PDF,
Paperless, PIF credentials, production index or cloud endpoint is used here.
"""

import argparse
import base64
import hashlib
import json
import os
import time
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator

from scripts.e2e_model_contract_benchmark import INSTRUCTIONS, SCHEMA
from scripts.e2e_real_benchmark import CASES

ROOT = Path("local/e2e_real/candidate-benchmark")
SOCKET = ROOT / "ipc/ollama.sock"
MODELS = ["qwen3-vl:4b-instruct-q4_K_M", "gemma4:e2b-it-q4_K_M"]
VISION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["floor_reference", "energy_class", "equipment_status"],
    "properties": {
        "floor_reference": {"type": "string", "maxLength": 80},
        "energy_class": {"type": "string", "maxLength": 20},
        "equipment_status": {"enum": ["documented", "planned", "unknown", "conflict"]},
    },
}


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    path.chmod(0o600)


class OfflineGPU:
    def __init__(self, model):
        self.model = model
        metadata = json.loads(
            (Path("local/models/download-status") / (model.split(":")[0] + ".download.json")).read_text()
        )
        assert metadata["model"] == model and metadata["status"] == "downloaded_not_benchmarked"
        self.digest = metadata["digest"]
        self.client = httpx.Client(
            transport=httpx.HTTPTransport(uds=str(SOCKET.resolve())),
            base_url="http://localhost",
            trust_env=False,
            timeout=330,
        )
        probe = json.loads(SOCKET.with_name("attestation.json").read_text())
        assert probe["interfaces"] == ["lo"] and probe["routes"] == 0
        assert probe["cloud_disabled"] and probe["outbound_errno"] != 0
        assert self.call("/api/version")["version"] == "0.40.13"
        tags = {row["name"]: row for row in self.call("/api/tags")["models"]}
        assert tags[model]["digest"] == self.digest
        show = self.call("/api/show", {"model": model})
        assert not show.get("remote_host") and not show.get("remote_model")

    def call(self, path, body=None):
        response = self.client.request("GET" if body is None else "POST", path, json=body)
        response.raise_for_status()
        return response.json()

    def gpu(self):
        for row in self.call("/api/ps").get("models", []):
            if row.get("name", row.get("model")) == self.model and row.get("digest") == self.digest:
                if row.get("size_vram", 0) > 0:
                    return {"gpu_verified": True, "size_vram": row["size_vram"]}
        return None

    def infer(self, messages, schema, context=6144, predict=1600):
        options = {"temperature": 0, "num_ctx": context, "num_predict": predict, "num_gpu": 999}
        started = time.monotonic()
        if self.gpu() is None:
            self.call(
                "/api/generate",
                {"model": self.model, "prompt": "", "stream": False, "options": options, "keep_alive": "30s"},
            )
        assert self.gpu() is not None, "CUDA residency required; CPU fallback refused"
        result = self.call(
            "/api/chat",
            {
                "model": self.model,
                "stream": False,
                "think": False,
                "format": schema,
                "messages": messages,
                "options": options,
                "keep_alive": "30s",
            },
        )
        assert result.get("done") is True and result.get("model") == self.model
        gpu = self.gpu()
        assert gpu is not None, "GPU execution could not be verified"
        result["_local_gpu"] = gpu
        result["_elapsed_seconds"] = time.monotonic() - started
        return result


def score(case, body):
    try:
        output = json.loads(body["message"]["content"])
        valid = not list(Draft202012Validator(SCHEMA).iter_errors(output))
    except (ValueError, KeyError):
        output, valid = {}, False
    rows = output.get("entities", []) if isinstance(output, dict) else []
    if not isinstance(rows, list):
        rows, valid = [], False
    rows = [row for row in rows if isinstance(row, dict)]
    grounded = bool(rows) and all(
        isinstance(row.get("evidence"), dict)
        and isinstance(row["evidence"].get("quote"), str)
        and bool(row["evidence"]["quote"])
        and row["evidence"].get("quote") in case["text"]
        and row["evidence"].get("page") == 1
        for row in rows
    )
    matched = sum(
        any(
            row.get("kind") == kind
            and (
                not value
                or value.casefold()
                in " ".join(str(row.get(k) or "") for k in ("value", "model", "manufacturer", "reference")).casefold()
            )
            and row.get("status") == state
            for row in rows
        )
        for kind, value, state in case["expected"]
    )
    return {
        "json_valid": valid,
        "evidence_valid": grounded,
        "expected": len(case["expected"]),
        "matched": matched,
        "entities": len(rows),
        "output": output,
    }


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True, choices=MODELS)
    model = parser.parse_args().model
    root = ROOT / model.split(":")[0]
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (root / "text.private.json").exists() or (root / "vision.private.json").exists():
        raise RuntimeError("Preserve the previous results; use a fresh benchmark directory")
    engine = OfflineGPU(model)
    results = []
    try:
        for index, case in enumerate(CASES):
            body = engine.infer(
                [{"role": "system", "content": INSTRUCTIONS}, {"role": "user", "content": case["text"]}],
                SCHEMA,
            )
            row = {
                "model": model,
                "digest": engine.digest,
                "case": index + 1,
                **score(case, body),
                "elapsed_seconds": body["_elapsed_seconds"],
                "gpu": body["_local_gpu"],
                "input_tokens": body.get("prompt_eval_count"),
                "output_tokens": body.get("eval_count"),
                "done_reason": body.get("done_reason"),
            }
            results.append(row)
            save(root / "text.private.json", results)
            print(json.dumps({key: value for key, value in row.items() if key != "output"}), flush=True)
        # Exactly the image used for the installed Gemma3/Qwen3.5 comparison.
        image = Path("local/e2e_real/vision_synthetic.png").read_bytes()
        body = engine.infer(
            [
                {
                    "role": "user",
                    "content": "Lê a imagem. Qual a referência do pavimento da SALA, classe energética e estado do equipamento? Previsto significa planned. Devolve só JSON segundo este schema: "
                    + json.dumps(VISION_SCHEMA),
                    "images": [base64.b64encode(image).decode()],
                }
            ],
            VISION_SCHEMA,
            context=4096,
            predict=350,
        )
        output = json.loads(body["message"]["content"])
        valid = not list(Draft202012Validator(VISION_SCHEMA).iter_errors(output))
        expected = {"floor_reference": "SYN-VLM-42", "energy_class": "B", "equipment_status": "planned"}
        row = {
            "model": model,
            "digest": engine.digest,
            "image_sha256": hashlib.sha256(image).hexdigest(),
            "json_valid": valid,
            "correct_fields": sum(output.get(k) == v for k, v in expected.items()) if isinstance(output, dict) else 0,
            "elapsed_seconds": body["_elapsed_seconds"],
            "gpu": body["_local_gpu"],
            "input_tokens": body.get("prompt_eval_count"),
            "output_tokens": body.get("eval_count"),
            "done_reason": body.get("done_reason"),
            "output": output,
        }
        save(root / "vision.private.json", row)
        print(json.dumps({key: value for key, value in row.items() if key != "output"}), flush=True)
    finally:
        engine.client.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
