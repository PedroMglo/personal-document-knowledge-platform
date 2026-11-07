"""Actual generic PIF inference, typed facts, pgvector and source-gated queries."""

import hashlib
import json
import os
import subprocess
import sys
import time

from pif_sdk import PIFClient

from knowledge.adapters import adapter
from knowledge.auth import Principal
from knowledge.config import Registry
from knowledge.db import connection
from knowledge.pif_delivery import PreparedSource, activate_delivery, bind_delivery
from knowledge.query import QueryService
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure


def counts(domain):
    with connection(domain.dsn()) as conn:
        return {
            name: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"]
            for name, table in {
                "facts": "ingestion.proposals",
                "chunks": "documents.chunks",
                "vectors": "search.chunk_embeddings",
            }.items()
        }


def main():
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    registry = Registry.model_validate(state["registry"])
    registry.sync_token_env = "PAPERLESS_GENERIC_QUERY_TOKEN"
    domain = registry.domain(state["domain"]["id"])
    prepared = PreparedSource(**state["prepared"])
    result = {"generic_domain": True, "synthetic_astronomy_source": True, "before": counts(domain)}
    result_path = ROOT / "local/e2e_real/generic_run.private.json"
    if result_path.exists():
        save(
            result_path.with_name(result_path.name + f".{time.time_ns()}.previous"),
            json.loads(result_path.read_text()),
        )
    key = hashlib.sha256(json.dumps(state["pipeline"], sort_keys=True).encode()).hexdigest()
    with PIFClient("http://127.0.0.1:18765", state["pif_token"], state["project"]) as client:
        client.plan(state["pipeline"])
        client.register(state["pipeline"])
        run = client.submit(pipeline_ref="generic-documents-ai@1", idempotency_key=key, ttl_seconds=3600)
        bind_delivery(domain, prepared, client=client, run_id=run["id"], project=state["project"])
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
        started = time.monotonic()
        while run["state"] in {"queued", "running", "retrying"}:
            worker = subprocess.run(
                [sys.executable, "-m", "pif.cli", "worker", "--once"],
                env=environment,
                capture_output=True,
                timeout=480,
            )
            save(
                ROOT / "local/e2e_real/generic_worker.private.json",
                {
                    "returncode": worker.returncode,
                    "stdout": worker.stdout.decode(errors="replace"),
                    "stderr": worker.stderr.decode(errors="replace"),
                },
            )
            run = client.status(run["id"])
            if run["attempt"] > 1 or time.monotonic() - started > 480:
                raise RuntimeError("Generic integration failed; inspect private audit before retrying")
        result.update(pif_run_id=run["id"], state=run["state"], after=counts(domain))
        save(ROOT / "local/e2e_real/generic_run.private.json", result)
        assert run["state"] == "succeeded" and result["after"]["facts"] > 0
        result["activation"] = activate_delivery(
            registry,
            domain,
            prepared,
            client=client,
            run_id=run["id"],
            project=state["project"],
            pipeline=state["pipeline"]["pipeline_id"],
            target_ids=[t["id"] for t in state["pipeline"]["targets"]],
            processor_release=state["processor_release"],
            metrics={"model_revision": state["model_revision"]},
        )
        service = QueryService(
            registry,
            Principal(
                "generic-proof", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_GENERIC_QUERY_TOKEN"
            ),
        )
        facts = adapter("generic").documentary_facts(service, domain, "any", 100, 0)
        assert facts and all(row["evidence"]["page"] == 1 for row in facts)
        for mode in ["lexical", "semantic", "hybrid"]:
            assert service.search(domain.id, "telescópio", mode=mode)
        again = client.submit(pipeline_ref="generic-documents-ai@1", idempotency_key=key)
        assert again["id"] == run["id"] and counts(domain) == result["after"]
        save(ROOT / "local/e2e_real/generic_facts.private.json", json.loads(json.dumps(facts, default=str)))
        result.update(
            source_verified=True,
            typed_facts_retrieved=len(facts),
            idempotent=True,
            elapsed_seconds=time.monotonic() - started,
            no_house_schema=True,
        )
        save(ROOT / "local/e2e_real/generic_run.private.json", result)
        print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/generic_run_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "generic_run_error.private.json",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
