"""Synthetic local-model evidence diagnostics, not an ingestion/E2E substitute.

No SQL, routing or PIF execution here. Full generated claims stay private.
Uses the same public extraction spec and PDF text; reports rejection categories
only. Any processor correction must subsequently pass the real PIF pipeline.
"""

import hashlib
import importlib.util
import json
import os
import sys
import unicodedata
from collections import Counter
from io import BytesIO

import httpx
from jsonschema import validate
from pypdf import PdfReader

from knowledge.ollama_gpu import gpu_state, prepare_gpu
from scripts.e2e_pif_prepare import MODEL_DIGEST, save
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    directory = ROOT / "local/e2e_real/office-evidence-diagnostic"
    directory.mkdir(mode=0o700, exist_ok=True)
    manifest = json.loads((ROOT / "processors/document_ai/dist/document-ai.json").read_text())
    spec = manifest["structured_output"]
    module_spec = importlib.util.spec_from_file_location("document_evidence", ROOT / "processors/document_ai/pif_document_ai/__init__.py")
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    result = {"diagnostic_only": True, "model": "qwen3:8b", "cases": {}}
    with httpx.Client(base_url="http://127.0.0.1:11435", trust_env=False, timeout=300) as client:
        tags = client.get("/api/tags")
        tags.raise_for_status()
        assert any(row["name"] == "qwen3:8b" and row["digest"] == MODEL_DIGEST for row in tags.json()["models"])
        for kind in ["docx", "eml"]:
            body = (ROOT / "local/e2e_real/office-v4" / (kind + ".archive.private.pdf")).read_bytes()
            reader = PdfReader(BytesIO(body), strict=True)
            assert len(reader.pages) == 1
            text = reader.pages[0].extract_text() or ""
            assert "SYN-V4-" in text  # Only generated synthetic fixtures.
            options, _, _ = prepare_gpu(client, "qwen3:8b", MODEL_DIGEST, context=8192, layers=999)
            response = client.post("/api/generate", json={"model": "qwen3:8b", "system": spec["instructions"],
                "prompt": json.dumps({"text": text, "context": {"physical_page": 1}}, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                "format": spec["response_schema"], "stream": False, "think": False, "truncate": False, "shift": False,
                "options": {**options, "temperature": 0, "seed": 0, "num_predict": 4096, "num_ctx": 8192}})
            response.raise_for_status()
            raw = response.json()
            assert raw["done"] and raw["done_reason"] == "stop"
            gpu = gpu_state(client, "qwen3:8b", MODEL_DIGEST)
            claims = json.loads(raw["response"])
            validate(claims, spec["response_schema"])
            save(directory / (kind + ".outputs.private.json"), {"output": claims, "input_sha256": hashlib.sha256(text.encode()).hexdigest(), "gpu": gpu})
            reasons, recovery = Counter(), Counter()
            for claim in claims["claims"]:
                quote = claim["evidence"]["quote"]
                found = module.span(text, quote)
                if claim["evidence"]["page"] != 1:
                    reasons["page"] += 1
                elif found is None:
                    reasons["quote"] += 1
                    for name, transform in [("casefold", str.casefold), ("nfc", lambda s: unicodedata.normalize("NFC", s)), ("nfkc", lambda s: unicodedata.normalize("NFKC", s))]:
                        recovery["quote_" + name] += module.span(transform(text), transform(quote)) is not None
                else:
                    actual = text[found[0]:found[1]]
                    invalid = [field for field in ["subject", "value"] if claim[field] is not None and module.span(actual, claim[field]) is None]
                    if not invalid:
                        reasons["accepted"] += 1
                    for field in invalid:
                        reasons[field] += 1
                        recovery[field + "_casefold"] += module.span(actual.casefold(), claim[field].casefold()) is not None
            result["cases"][kind] = {"claims": len(claims["claims"]), "reasons": dict(reasons), "recoverable": dict(recovery),
                "gpu_verified": gpu["gpu_verified"], "text_nfc_changed": unicodedata.normalize("NFC", text) != text}
    save(directory / "result.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        sys.exit(1)
