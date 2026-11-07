"""Exercise the production reconciler against the real SDK/API and worker."""

import json
import os
import subprocess
import sys
import time

from pif_sdk import PIFClient

from knowledge.auth import Principal
from knowledge.config import Registry
from knowledge.query import QueryService
from knowledge.sync import reconcile
from scripts.e2e_pif_prepare import save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.e2e_pif_run import sql_counts, worker_env
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.umask(0o077)
    state = json.loads(PRIVATE_STATE.read_text())
    os.environ.update(state["environment"])
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    os.environ["PIF_PRIVATE_CONTROL_TOKEN"] = state["pif_token"]
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    registry = registry.model_copy(update={"domains": [domain]})
    binding = {
        "endpoint": "http://127.0.0.1:18765",
        "token_env": "PIF_PRIVATE_CONTROL_TOKEN",
        "paperless_token_env": "PAPERLESS_PRIVATE_READER_TOKEN",
        "project": state["project"],
        "pipeline_template": state["pipeline_definition"],
        "processor_release": state["processor_release"],
        "model_revision": state["model_revision"],
    }
    path = ROOT / "local/e2e_real/pif-bindings.private.json"
    save(path, {"version": 1, "domains": {domain.id: binding}})
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(path)
    before = sql_counts(domain, state["prepared"]["source_id"])
    first = reconcile(registry, mode="pif")
    assert first["pending_pif_runs"] == 1 and first["processed"] == 0
    service = QueryService(
        registry,
        Principal(
            "private-source-gate",
            frozenset({domain.id}),
            frozenset({"read"}),
            "PAPERLESS_PRIVATE_READER_TOKEN",
        ),
    )
    assert service.search(domain.id, "pavimento", mode="lexical") == []
    started = time.monotonic()
    print(json.dumps({"event": "reconciler_submitted_real_pif", "pending_source_hidden": True}), flush=True)
    # Running the official one-shot worker is a separate integration-test step;
    # the Knowledge reconciler itself never launches or replaces PIF workers.
    completed = subprocess.run(
        [sys.executable, "-m", "pif.cli", "worker", "--once"],
        env=worker_env(state),
        capture_output=True,
        timeout=5000,
    )
    save(
        ROOT / "local/e2e_real/sync_worker.private.json",
        {
            "returncode": completed.returncode,
            "stdout": completed.stdout.decode(errors="replace"),
            "stderr": completed.stderr.decode(errors="replace"),
        },
    )
    activated = reconcile(registry, mode="pif")
    assert activated["pending_pif_runs"] == 0 and activated["processed"] == 1
    assert service.search(domain.id, "pavimento", mode="hybrid")
    with PIFClient(binding["endpoint"], state["pif_token"], state["project"]) as client:
        run_count_before = client.request("GET", "/v1/metrics")
        repeated = reconcile(registry, mode="pif")
        assert repeated["processed"] == 0 and repeated["pending_pif_runs"] == 0
        assert client.request("GET", "/v1/metrics") == run_count_before
    result = {
        "actual_reconciler": True,
        "before": before,
        "after": sql_counts(domain, state["prepared"]["source_id"]),
        "pending_source_hidden": True,
        "activated": True,
        "no_duplicate_pif_run": True,
        "elapsed_seconds": time.monotonic() - started,
    }
    save(ROOT / "local/e2e_real/pif_sync.private.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/pif_sync_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "pif_sync_error.private.json",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
