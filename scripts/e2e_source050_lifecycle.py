"""Revoke/update synthetic source A while preserving source B through PIF0.5.

Direct SDK submission isolates PIF's retraction proof from Knowledge cleanup.
Restoration subsequently uses the normal Knowledge reconciler, worker and gates.
"""

import copy
import hashlib
import json
import os
import time

import httpx
from pif_sdk import PIFClient

from knowledge.auth import Denied, Principal
from knowledge.db import connection
from knowledge.indexing import revoke
from knowledge.pif_delivery import PreparedSource, activate_delivery, bind_delivery
from knowledge.query import QueryService
from scripts.e2e_pif_050 import DIRECTORY, ENDPOINT, STATE, pdf, run, runtime, sql_counts, workers
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure
from scripts.qa_guard import require_legacy_archive_available


def main():
    require_legacy_archive_available(ROOT)
    os.umask(0o077)
    configure()
    state, registry, domain = runtime()
    original_result = json.loads((DIRECTORY / "result.json").read_text())
    save(DIRECTORY / "initial-result.json", original_result)
    original_prepared = [PreparedSource(**row) for row in state["prepared"]]
    a, b = state["documents"]["A"], state["documents"]["B"]
    before = sql_counts(domain)

    def hashes(identifier):
        with connection(domain.dsn()) as conn:
            return [
                row["content_hash"]
                for row in conn.execute(
                    "SELECT c.content_hash FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id WHERE s.paperless_id=%s ORDER BY c.chunk_no",
                    (identifier,),
                ).fetchall()
            ]

    b_hashes = hashes(b)
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=120,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as archive:
        response = archive.patch(f"/api/documents/{a}/", json={"tags": [state["tags"]["KB/PIF050"]]})
        response.raise_for_status()
        service = QueryService(
            registry,
            Principal(
                "source050-lifecycle", frozenset({domain.id}), frozenset({"read"}), "PIF050_SOURCE_TOKEN"
            ),
        )
        assert all(
            row["paperless_document_id"] != a
            for row in service.search(domain.id, "telescópio", mode="lexical")
        )
        assert sql_counts(domain) == before  # No Knowledge cleanup before the PIF proof.
        pipeline = copy.deepcopy(state["pipeline"])
        pipeline["revision"] = 2
        pipeline["processors"][0]["with"]["source_refs"] = {
            str(row.paperless_id): row.processor_reference() for row in original_prepared
        }
        key = hashlib.sha256(json.dumps(pipeline, sort_keys=True).encode()).hexdigest()
        with PIFClient(ENDPOINT, state["pif_token"], state["project"]) as client:
            client.plan(pipeline)
            client.register(pipeline)
            submitted = client.submit(pipeline_ref="bounded-documents@2", idempotency_key=key)
        status = workers(state, submitted["id"])
        assert status["state"] == "succeeded"
        after = sql_counts(domain)
        assert set(after) == {str(b)} and after[str(b)]["chunks"] == after[str(b)]["vectors"] == 144
        assert hashes(b) == b_hashes
        with connection(domain.dsn()) as conn:
            assert (
                conn.execute(
                    "SELECT count(*) AS n FROM ingestion.proposals WHERE pif_source=%s", (str(a),)
                ).fetchone()["n"]
                == 0
            )
        revoke(domain, a)  # State cleanup only after PIF's SQL retraction was proved.
        with PIFClient(ENDPOINT, state["pif_token"], state["project"]) as client:
            prepared_b = next(row for row in original_prepared if row.paperless_id == b)
            bind_delivery(domain, prepared_b, client=client, run_id=status["id"], project=state["project"])
            activate_delivery(
                registry,
                domain,
                prepared_b,
                client=client,
                run_id=status["id"],
                project=state["project"],
                pipeline=pipeline["pipeline_id"],
                target_ids=[target["id"] for target in pipeline["targets"]],
                processor_release=state["processor_release"],
                metrics={"model_revision": state["model_revision"]},
                execution_profile="source",
            )
        result = {
            "pif_retraction_run": status["id"],
            "live_source_denied_before_sync": True,
            "knowledge_did_not_purge_before_pif_proof": True,
            "pif_retracted_a_only": True,
            "source_b_144_hashes_preserved": True,
            "after_retraction": after,
        }
        save(DIRECTORY / "lifecycle.json", result)
        # New native PDF version of A, keeping the original generated fixture.
        body = pdf("A", "051")
        path = DIRECTORY / "A.version051.original.private.pdf"
        path.write_bytes(body)
        path.chmod(0o600)
        response = archive.post(
            f"/api/documents/{a}/update_version/",
            files={"document": ("synthetic-source050-version2.pdf", body, "application/pdf")},
        )
        response.raise_for_status()
        for _ in range(300):
            response = archive.get(f"/api/documents/{a}/")
            response.raise_for_status()
            if "SYN-SOURCE-A-051" in response.json()["content"]:
                break
            time.sleep(1)
        else:
            raise RuntimeError("Source version processing deadline")
        original = archive.get(f"/api/documents/{a}/download/?original=true")
        original.raise_for_status()
        assert hashlib.sha256(original.content).digest() == hashlib.sha256(body).digest()
        response = archive.patch(f"/api/documents/{a}/", json={"tags": list(state["tags"].values())})
        response.raise_for_status()
    state["queries"] = ["SYN-SOURCE-A-051", "SYN-SOURCE-B-050"]
    save(STATE, state)
    run(False)  # Normal integration: fresh dispatch, per-source worker and activation.
    latest = json.loads((DIRECTORY / "result.json").read_text())
    assert hashes(b) == b_hashes
    with connection(domain.dsn()) as conn:
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id WHERE s.paperless_id=%s AND c.content LIKE %s",
                (a, "%SYN-SOURCE-A-050%"),
            ).fetchone()["n"]
            == 0
        )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM documents.sources WHERE paperless_id=%s", (a,)
            ).fetchone()["n"]
            == 1
        )
    # An obsolete callback must fail without revoking the newly active generation.
    with PIFClient(ENDPOINT, state["pif_token"], state["project"]) as client:
        try:
            activate_delivery(
                registry,
                domain,
                next(row for row in original_prepared if row.paperless_id == a),
                client=client,
                run_id=original_result["run_id"],
                project=state["project"],
                pipeline=pipeline["pipeline_id"],
                target_ids=[target["id"] for target in pipeline["targets"]],
                processor_release=state["processor_release"],
                metrics={"model_revision": state["model_revision"]},
                execution_profile="source",
            )
        except Denied:
            pass
        else:
            raise RuntimeError("Stale activation was accepted")
    with connection(domain.dsn()) as conn:
        row = conn.execute(
            "SELECT state,activation_run_id FROM documents.sources WHERE paperless_id=%s", (a,)
        ).fetchone()
        assert row["state"] == "active" and row["activation_run_id"] == latest["run_id"]
    result.update(
        status="PASS",
        new_version_run=latest["run_id"],
        new_version_original_sha256=True,
        old_text_removed_sql=True,
        restored_counts=sql_counts(domain),
        stale_callback_denied=True,
        new_generation_remains_active=True,
        synthetic_only=True,
        private_baseline_untouched=True,
    )
    save(DIRECTORY / "lifecycle.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            DIRECTORY / "lifecycle-error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}),
            flush=True,
        )
        raise SystemExit(1)
