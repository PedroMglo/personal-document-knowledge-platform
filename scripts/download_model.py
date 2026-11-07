"""Download a pinned public model locally; resume interrupted transfers, verify SHA256."""

import hashlib
import json
import os
import subprocess
from pathlib import Path

MODEL = "minishlab/potion-multilingual-128M"
REVISION = "73908c3438cf03b6a01bcb9611d62b23d0726f08"
EXPECTED_SHA256 = "14b5eb39cb4ce5666da8ad1f3dc6be4346e9b2d601c073302fa0a31bf7943397"
EXPECTED_SIZE = 512361560


def install(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    # curl is a fallback after hf download transport failures in this environment.
    # Only the model author's HTTPS URL is used. No tokens or remote Python code.
    for filename in ["config.json", "tokenizer.json", "model.safetensors"]:
        final = path / filename
        if final.exists():
            continue
        part = path / (filename + ".partial")
        if filename == "model.safetensors" and part.exists() and part.stat().st_size == EXPECTED_SIZE:
            with part.open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() == EXPECTED_SHA256:
                    part.rename(final)
                    continue
        command = [
            "curl",
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--connect-timeout",
            "20",
            "--max-time",
            "300",
            "--continue-at",
            "-",
            f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{filename}",
            "--output",
            str(part),
        ]
        # Bounded retries retain partial files so another invocation can continue.
        for _ in range(4):
            run = subprocess.run(command, check=False)
            if run.returncode == 0:
                break
        else:
            raise RuntimeError("Download incomplete; rerun to resume. No model activated.")
        if filename == "model.safetensors":
            with part.open("rb") as stream:
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if part.stat().st_size != EXPECTED_SIZE or digest != EXPECTED_SHA256:
                raise ValueError("Pinned model checksum mismatch; model not activated")
        part.rename(final)
    with (path / "model.safetensors").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != EXPECTED_SHA256:
            raise ValueError("Local model checksum mismatch")
    (path / "knowledge-model.json").write_text(json.dumps({"model": MODEL, "revision": REVISION}))
    print("Pinned local multilingual embedding model verified")


if __name__ == "__main__":
    install(Path(os.environ.get("KNOWLEDGE_MODEL_PATH", "local/models/potion")))
