"""Real Paperless routing revocation and PIF reprocessing, synthetic source only."""

import json
import os
import subprocess
import sys

import httpx

from knowledge.adapters import adapter
from knowledge.auth import Principal
from knowledge.config import Registry
from knowledge.query import QueryService
from knowledge.sync import reconcile
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_generic_run import counts
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    os.environ["PIF_GENERIC_CONTROL_TOKEN"] = state["pif_token"]
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    registry = registry.model_copy(update={"domains": [domain]})
    binding = {
        "endpoint": "http://127.0.0.1:18765",
        "token_env": "PIF_GENERIC_CONTROL_TOKEN",
        "paperless_token_env": "PAPERLESS_GENERIC_QUERY_TOKEN",
        "project": state["project"],
        "pipeline_template": state["pipeline"],
        "processor_release": state["processor_release"],
        "model_revision": state["model_revision"],
    }
    path = ROOT / "local/e2e_real/generic-bindings.private.json"
    save(path, {"version": 1, "domains": {domain.id: binding}})
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(path)
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    environment = {
        name: os.environ[name]
        for name in ["PATH", "PYTHONPATH", "PIF_HOME", "LANG", "LC_ALL"]
        if name in os.environ
    }
    environment.update(
        {
            key: value
            for key, value in state["environment"].items()
            if key in {"PIF_GENERIC_SINK_DSN", "PIF_GENERIC_PAPERLESS_TOKEN"}
        }
    )
    service = QueryService(
        registry,
        Principal(
            "generic-lifecycle", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_GENERIC_QUERY_TOKEN"
        ),
    )
    before = counts(domain)
    assert before["facts"] > 0

    def worker():
        result = subprocess.run(
            [sys.executable, "-m", "pif.cli", "worker", "--once"],
            env=environment,
            capture_output=True,
            timeout=480,
        )
        save(
            ROOT / "local/e2e_real/generic_lifecycle_worker.private.json",
            {
                "returncode": result.returncode,
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace"),
            },
        )

    document_id = state["prepared"]["paperless_id"]
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=30,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        raw = client.get(f"/api/documents/{document_id}/").json()
        assert raw["title"] == "Acceptance synthetic sample" and raw["page_count"] == 1
        tags = client.get("/api/tags/?page_size=100").json()["results"]
        approval = next(row["id"] for row in tags if row["name"] == domain.route.approval_tag)
        original_tags = raw["tags"]
        save(
            ROOT / "local/e2e_real/generic_tags_recovery.private.json",
            {"paperless_id": document_id, "tags": original_tags},
        )
        try:
            client.patch(
                f"/api/documents/{document_id}/",
                json={"tags": [tag for tag in original_tags if tag != approval]},
            ).raise_for_status()
            assert service.search(domain.id, "telescópio", mode="lexical") == []
            assert adapter("generic").documentary_facts(service, domain, "any", 100, 0) == []
            first = reconcile(registry, mode="pif")
            assert first["pending_pif_runs"] == 1
            worker()
            assert reconcile(registry, mode="pif")["pending_pif_runs"] == 0
            retracted = counts(domain)
            assert retracted == {"facts": 0, "chunks": 0, "vectors": 0}
        finally:
            client.patch(f"/api/documents/{document_id}/", json={"tags": original_tags}).raise_for_status()
    assert reconcile(registry, mode="pif")["pending_pif_runs"] == 1
    worker()
    activated = reconcile(registry, mode="pif")
    assert activated["processed"] == 1 and activated["pending_pif_runs"] == 0
    assert service.search(domain.id, "telescópio", mode="hybrid")
    assert adapter("generic").documentary_facts(service, domain, "confirmed", 100, 0) == []
    result = {
        "synthetic_source_only": True,
        "live_revocation": True,
        "pif_empty_snapshot_retraction": True,
        "before": before,
        "revoked": retracted,
        "after": counts(domain),
        "reprocessing": True,
        "human_approval_not_carried_to_new_run": True,
    }
    save(ROOT / "local/e2e_real/generic_lifecycle.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/generic_lifecycle_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "generic_lifecycle_error.private.json",
                }
            )
        )
        raise SystemExit(1)
