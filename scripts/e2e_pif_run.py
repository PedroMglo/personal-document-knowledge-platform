"""Actual PIF HTTP SDK, official worker, GPU inference, typed routing and SQL.

Default: public single-page synthetic fixture. --private requires the separately
authorized restricted archive-pages source prepared with the owner's PIF 0.3.2.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time

from pif_sdk import PIFClient

from knowledge.auth import Principal
from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.pif_delivery import PreparedSource, activate_delivery, bind_delivery
from knowledge.query import QueryService
from scripts.e2e_pif_prepare import STATE, save
from scripts.lab_env import ROOT, configure


def sql_counts(domain, source_id):
    with connection(domain.dsn()) as conn:
        counts = conn.execute(
            "SELECT record_type,count(*) AS n FROM core.documented_entities WHERE source_id=%s GROUP BY record_type",
            (source_id,),
        ).fetchall()
        return {
            "typed": {row["record_type"]: row["n"] for row in counts},
            "chunks": conn.execute(
                "SELECT count(*) AS n FROM documents.chunks WHERE source_id=%s", (source_id,)
            ).fetchone()["n"],
            "vectors": conn.execute(
                "SELECT count(*) AS n FROM search.chunk_embeddings e JOIN documents.chunks c ON c.id=e.chunk_id WHERE c.source_id=%s",
                (source_id,),
            ).fetchone()["n"],
        }


def worker_env(state):
    names = ["PATH", "PYTHONPATH", "PIF_HOME", "PIF_MODE", "LANG", "LC_ALL", "PYTHONUTF8"]
    result = {name: os.environ[name] for name in names if name in os.environ}
    result.update(
        PIF_HOME_SINK_DSN=state["environment"]["PIF_HOME_SINK_DSN"],
        PIF_TEST_PAPERLESS_TOKEN=state["environment"]["PIF_TEST_PAPERLESS_TOKEN"],
    )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private", action="store_true")
    private = parser.parse_args().private
    label = "real" if private else "synthetic"
    os.umask(0o077)
    configure()
    state_path = ROOT / "local/e2e_real/pif_real.private.json" if private else STATE
    state = json.loads(state_path.read_text())
    os.environ.update(state["environment"])
    os.environ.update(json.loads((ROOT / "local/paperless.lab.json").read_text()))
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    registry = Registry.model_validate(state["registry"])
    domain = Domain.model_validate(state["domain"])
    prepared = PreparedSource(**state["prepared"])
    result_path = ROOT / f"local/e2e_real/pif_{label}_run.private.json"
    if result_path.exists():
        history = result_path.with_name(result_path.name + f".{time.time_ns()}.previous")
        save(history, json.loads(result_path.read_text()))
    results = {
        "synthetic_only": not private,
        "code_version": __import__("pif").__version__,
        "before": sql_counts(domain, prepared.source_id),
    }
    with PIFClient("http://127.0.0.1:18765", state["pif_token"], state["project"], timeout=30) as client:
        plan = client.plan(state["pipeline_definition"])
        assert len(plan["effects"]) == len(state["target_ids"])
        client.register(state["pipeline_definition"])
        pipeline_ref = f"{state['pipeline']}@{state['pipeline_definition']['revision']}"
        key = hashlib.sha256(
            json.dumps(
                {"source": state["prepared"], "pipeline": state["pipeline_definition"]}, sort_keys=True
            ).encode()
        ).hexdigest()
        submitted = client.submit(pipeline_ref=pipeline_ref, idempotency_key=key, ttl_seconds=7200)
        run_id = submitted["id"]
        bind_delivery(domain, prepared, client=client, run_id=run_id, project=state["project"])
        results["run_id"] = run_id
        save(result_path, results)
        print(
            json.dumps({"event": "PIF submitted", "run_id": run_id, "synthetic_only": not private}),
            flush=True,
        )
        started = time.monotonic()
        while True:
            status = client.status(run_id)
            if status["state"] in {"succeeded", "failed", "partially_succeeded", "cancelled"}:
                break
            completed = subprocess.run(
                [sys.executable, "-m", "pif.cli", "worker", "--once"],
                env=worker_env(state),
                capture_output=True,
                timeout=5000,
            )
            save(
                ROOT / f"local/e2e_real/pif_{label}_worker.private.json",
                {
                    "returncode": completed.returncode,
                    "stdout": completed.stdout.decode(errors="replace"),
                    "stderr": completed.stderr.decode(errors="replace"),
                },
            )
            if time.monotonic() - started > 7200:
                raise RuntimeError("PIF worker deadline exceeded")
            time.sleep(0.5)
        results["status"] = status
        audit = client.request("GET", "/v1/logs")
        save(ROOT / f"local/e2e_real/pif_audit_{label}.private.json", audit)
        results["after"] = sql_counts(domain, prepared.source_id)
        save(result_path, results)
        if status["state"] != "succeeded":
            print(
                json.dumps(
                    {
                        "event": "PIF stopped",
                        "run_id": run_id,
                        "state": status["state"],
                        "error": status.get("error"),
                    }
                ),
                flush=True,
            )
            raise RuntimeError("PIF did not complete successfully")
        assert sum(results["after"]["typed"].values()) > 0
        assert results["after"]["vectors"] == results["after"]["chunks"] > 0
        metrics = {"model_revision": state["model_revision"]}
        rows = audit if isinstance(audit, list) else audit.get("items", audit.get("results", []))
        for row in rows:
            data = row.get("body", {})
            if isinstance(data, str):
                data = json.loads(data)
            if data.get("run_id") == run_id and row.get("event") == "inference_completed":
                metrics.update(data.get("metrics", {}))
        results["activation"] = activate_delivery(
            registry,
            domain,
            prepared,
            client=client,
            run_id=run_id,
            project=state["project"],
            pipeline=state["pipeline"],
            target_ids=state["target_ids"],
            processor_release=state["processor_release"],
            metrics=metrics,
        )
        again = client.submit(pipeline_ref=pipeline_ref, idempotency_key=key, ttl_seconds=7200)
        assert again["id"] == run_id and sql_counts(domain, prepared.source_id) == results["after"]
        service = QueryService(
            registry,
            Principal(
                "private-pif-proof" if private else "synthetic-pif-proof",
                frozenset({domain.id}),
                frozenset({"read"}),
                "PAPERLESS_PRIVATE_READER_TOKEN" if private else "PAPERLESS_READER_TOKEN",
            ),
        )
        for mode in ["lexical", "semantic", "hybrid"]:
            retrieved = service.search(domain.id, "pavimento" if private else "quartzo", mode=mode)
            assert (
                retrieved
                and retrieved[0]["paperless_document_id"] == prepared.paperless_id
                and isinstance(retrieved[0]["page"], int)
                and retrieved[0]["page"] >= 1
            )
        entities = service.documented_entities(domain.id)
        assert entities and all(row["extraction_run_id"] == run_id for row in entities)
        results.update(
            idempotent_submit=True,
            source_verified=True,
            search_modes=["lexical", "semantic", "hybrid"],
            entities_retrievable=len(entities),
            elapsed_seconds=time.monotonic() - started,
            metrics=metrics,
        )
        save(result_path, results)
        print(json.dumps({k: v for k, v in results.items() if k not in {"status", "metrics"}}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/pif_run_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "pif_run_error.private.json",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
