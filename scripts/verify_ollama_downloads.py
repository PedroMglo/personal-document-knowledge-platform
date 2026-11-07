"""Verify complete model blobs without inference, network or private documents."""

import hashlib
import json
import os
import re
from pathlib import Path


def main():
    os.umask(0o077)
    root = Path("local/models/ollama-downloads")
    status = Path("local/models/download-status")
    checked = set()
    total = 0
    records = []
    for name in ["qwen3-vl", "gemma4"]:
        receipt = json.loads((status / (name + ".download.json")).read_text())
        model, tag = receipt["model"].split(":", 1)
        assert model == name and re.fullmatch(r"[A-Za-z0-9_.-]+", tag)
        path = root / "manifests/registry.ollama.ai/library" / model / tag
        raw = path.read_bytes()
        manifest = json.loads(raw)
        # The runtime's model digest is verified separately through /api/tags.
        # Local manifest serialization/annotations need not hash to that value.
        for layer in [manifest["config"], *manifest["layers"]]:
            digest = layer["digest"]
            assert re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
            blob = root / "blobs" / digest.replace(":", "-")
            assert blob.stat().st_size == layer["size"]
            if digest not in checked:
                with blob.open("rb") as stream:
                    assert hashlib.file_digest(stream, "sha256").hexdigest() == digest[7:]
                checked.add(digest)
                total += blob.stat().st_size
        records.append({"model": receipt["model"], "runtime_model_digest": receipt["digest"],
                        "local_manifest_sha256": hashlib.sha256(raw).hexdigest(),
                        "blobs_verified": len(manifest["layers"]) + 1})
    result = {"models": records, "unique_blobs_verified": len(checked), "bytes_verified": total,
              "all_blob_sha256_match": True, "inference_calls": 0}
    target = status / "weights_verification.json"
    target.write_text(json.dumps(result, indent=2) + "\n")
    target.chmod(0o600)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
