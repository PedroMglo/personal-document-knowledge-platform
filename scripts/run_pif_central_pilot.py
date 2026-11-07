"""Run one prepared source through the official central PIF and verify SQL.

No local worker, provider invocation or retry engine. The same persisted PIF
run is observed after a client timeout; a failed/partial run is never activated.
"""

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

from pif_sdk import PIFClient

from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.pif_sync import credential
from knowledge.sync import reconcile
from scripts.e2e_pif_prepare import save
from scripts.lab_env import configure
from scripts.prepare_pif_central_pilot import DIRECTORY, STATE


def counts(domain):
    with connection(domain.dsn()) as conn:
        result = {name: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"]
                  for name, table in [("sources", "documents.sources"), ("chunks", "documents.chunks"),
                                      ("embeddings", "search.chunk_embeddings"), ("receipts", "public.pif_receipts")]}
        dimensions = conn.execute("SELECT DISTINCT vector_dims(embedding) AS n FROM search.chunk_embeddings").fetchall()
        result["dimensions"] = sorted(row["n"] for row in dimensions)
        tables = (["core.documented_" + name for name in ["rooms", "materials", "equipment", "energy", "maintenance", "relations"]]
                  + ["ingestion.ai_pending_entities"]) if domain.adapter == "home" else ["ingestion.proposals"]
        result["typed_entities"] = {table: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"] for table in tables}
        result["duplicate_chunks"] = conn.execute(
            "SELECT count(*) AS n FROM (SELECT source_id,chunk_no FROM documents.chunks GROUP BY source_id,chunk_no HAVING count(*)>1) d").fetchone()["n"]
        result["active_sources"] = conn.execute("SELECT count(*) AS n FROM documents.sources WHERE state='active'").fetchone()["n"]
    return result


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--domain", choices=["home", "personal"], required=True)
    parser.add_argument("--runner-file", type=Path, required=True)
    parser.add_argument("--verifier-file", type=Path, required=True)
    parser.add_argument("--endpoint", default="https://pif.tailbdd92e.ts.net")
    args = parser.parse_args()
    configure()
    state = json.loads(STATE.read_text())["domains"][args.domain]
    assert state["visible_sources"] == 1 and state["ocr_and_metadata_verified"]
    assert state["project"].startswith("knowledge.qa008.")
    os.environ.update(state["environment"])
    domain = Domain.model_validate(state["domain"])
    registry = Registry.model_validate(json.loads((DIRECTORY / (args.domain + ".registry.private.json")).read_text()))
    runner_file, verifier_file = args.runner_file.resolve(), args.verifier_file.resolve()
    runner = credential(filename=str(runner_file))
    verifier = credential(filename=str(verifier_file))
    binding = {"version": 1, "domains": {domain.id: {
        "endpoint": args.endpoint, "project": state["project"], "token_file": str(runner_file),
        "verification_token_file": str(verifier_file), "paperless_token_env": state["prefix"] + "_SOURCE_TOKEN",
        "pipeline_template": state["pipeline_template"], "processor_release":
            "knowledge." + ("home" if args.domain == "home" else "document") + "-ai@1.1.0",
        "model_revision": domain.answer_model.revision, "submission_mode": "ephemeral", "ttl_seconds": 86400,
        "template_sha256": hashlib.sha256(json.dumps(state["pipeline_template"], sort_keys=True).encode()).hexdigest(),
        "audit_transport": "run-snapshot-v1"}}}
    binding_path = DIRECTORY / (args.domain + ".binding.private.json")
    if binding_path.exists():
        assert json.loads(binding_path.read_text()) == binding, "Keep the same approved binding during a run"
    else:
        save(binding_path, binding)
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(binding_path)
    result_path = DIRECTORY / (args.domain + ".result.private.json")
    if result_path.exists() and json.loads(result_path.read_text()).get("status") == "PASS":
        print(json.dumps({"status": "ALREADY_PASSED", "domain": args.domain, "new_run_created": False}))
        return
    before_path = DIRECTORY / (args.domain + ".before.private.json")
    if not before_path.exists():
        before = counts(domain)
        assert not any(before[name] for name in ["sources", "chunks", "embeddings", "receipts"])
        save(before_path, before)
    started = time.monotonic()
    first = reconcile(registry, mode="pif")
    save(DIRECTORY / (args.domain + ".first-reconcile.private.json"), first)
    with connection(os.environ[registry.control_dsn_env]) as conn:
        dispatch = conn.execute("SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC LIMIT 1", (domain.id,)).fetchone()
    assert dispatch and len(dispatch["prepared_sources"]) == 1
    run_id = dispatch["pif_run_id"]
    save(DIRECTORY / (args.domain + ".run.private.json"), {"run_id": run_id, "project": state["project"]})
    print(json.dumps({"domain": args.domain, "run_id": run_id, "stage": "submitted_or_resumed"}), flush=True)
    with PIFClient(args.endpoint, runner, state["project"], timeout=30) as client:
        status = client.wait(run_id, timeout=1800)
    save(DIRECTORY / (args.domain + ".terminal.private.json"), status)
    assert status["state"] == "succeeded" and status["attempt"] == 1, "Keep failed/partial/retried pilot pending"
    activated = reconcile(registry, mode="pif")
    assert activated["pending_pif_runs"] == 0 and activated["pending_sources"] == 0
    with PIFClient(args.endpoint, verifier, state["project"], timeout=30) as client:
        audit = client.audit(run_id)
    save(DIRECTORY / (args.domain + ".audit.private.json"), audit)
    after = counts(domain)
    assert after["sources"] == after["active_sources"] == 1
    assert after["chunks"] > 0 and after["embeddings"] == after["chunks"]
    assert after["dimensions"] == [1024] and after["duplicate_chunks"] == 0
    assert sum(after["typed_entities"].values()) > 0
    # A further reconciliation must reuse this dispatch without another inference.
    stable = reconcile(registry, mode="pif")
    assert stable["pending_pif_runs"] == 0 and counts(domain) == after
    with connection(os.environ[registry.control_dsn_env]) as conn:
        dispatches = conn.execute("SELECT pif_run_id FROM pif_dispatches WHERE domain_id=%s", (domain.id,)).fetchall()
    assert [row["pif_run_id"] for row in dispatches] == [run_id]
    result = {"status": "PASS", "domain": args.domain, "project": state["project"], "run_id": run_id,
              "state": status["state"], "attempt": status["attempt"], "sql": after,
              "audit_transport": "official-sdk-run-snapshot-v1", "audit_events": len(audit),
              "typed_entities": sum(after["typed_entities"].values()), "idempotent": True,
              "central_worker_only": True, "elapsed_seconds": round(time.monotonic() - started, 3)}
    save(result_path, result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "run-error.private.json", {"error_type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
