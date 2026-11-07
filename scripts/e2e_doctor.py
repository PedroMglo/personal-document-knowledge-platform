"""Verify diagnostics against real services without inference or private output."""

import json
import os

from knowledge.config import Registry
from knowledge.diagnostics import diagnose
from scripts.e2e_generic_prepare import STATE as GENERIC_STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure


def main():
    os.umask(0o077)
    configure()
    os.environ.update(json.loads((ROOT / "local/paperless.lab.json").read_text()))
    private = json.loads((ROOT / "local/e2e_real/pif_real.private.json").read_text())
    generic = json.loads(GENERIC_STATE.read_text())
    os.environ.update(private["environment"])
    os.environ.update(generic["environment"])
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    registry = Registry.model_validate(generic["registry"])
    log = ROOT / "local/e2e_real/inference_transport.private.jsonl"
    before = log.stat().st_size
    result = diagnose(registry)
    save(ROOT / "local/e2e_real/doctor.private.json", result)
    assert result["paperless"]["available"] and result["control"]["database_matches"]
    for domain in result["domains"].values():
        assert domain["available"] and domain["database_matches"] and domain["pgvector"]
        assert domain["embedding_model"]["available"]
        if domain["answer_model"] is not None:
            assert domain["answer_model"]["available"]
    assert log.stat().st_size == before
    print(json.dumps({"doctor_real_services": "PASS", "domains": len(result["domains"]), "inference_calls": 0}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "local/e2e_real/doctor_error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1)
