"""One real-document validation on existing central PIF QA refs and SQL only.

Private text/results never enter stdout. Only restored Paperless18090 metadata
and the dedicated QA projection may change. No upload/OCR/production writes.
"""

import argparse
import hashlib
import json
import os
import time
from contextlib import closing
from pathlib import Path

from pif_sdk import PIFClient

from knowledge.backup import file_digest
from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless
from knowledge.pif_sync import credential
from knowledge.sync import reconcile
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure
from scripts.pif_run_monitor import wait_existing
from scripts.prepare_pif_central_pilot import BASE
from scripts.prepare_pif_central_pilot import DIRECTORY as PILOT
from scripts.prepare_pif_central_pilot import STATE as PILOT_STATE
from scripts.run_pif_central_pilot import counts

DIRECTORY = PILOT / "final-real"
STATE = DIRECTORY / "state.private.json"


def context():
    configure()
    current = json.loads(PILOT_STATE.read_text())["domains"]["home"]
    assert current["project"].startswith("knowledge.qa008.home.") and BASE == "http://127.0.0.1:18090"
    assert current["database"].startswith("e2e_central_home_")
    os.environ.update(current["environment"])
    registry = Registry.model_validate(json.loads((PILOT / "home.registry.private.json").read_text()))
    domain = Domain.model_validate(current["domain"])
    return current, registry, domain


def prepare():
    current, _, domain = context()
    if STATE.exists() and json.loads(STATE.read_text()).get("prepared"):
        print(json.dumps({"status": "ALREADY_PREPARED", "new_upload_or_ocr": False}))
        return
    connection_config = json.loads((PILOT / "home.paperless.connection.private.json").read_text())["config"]
    assert connection_config["url"] == BASE and connection_config["max_pdf_pages"] >= 83
    source = Paperless(BASE, current["source_token"])
    with closing(source):
        visible = list(source.objects("documents"))
        assert {row["id"] for row in visible} == {current["document_id"]}, (
            "Preserve unexpected existing source visibility"
        )
    private = json.loads((ROOT / "local/paperless.lab.json").read_text())
    with closing(Paperless(BASE, private["PAPERLESS_ADMIN_TOKEN"])) as admin:
        documents = list(admin.objects("documents"))
        candidates = [row for row in documents if row.get("page_count") == 83]
        assert len(candidates) == 1, "Resolve the real document without titles or invented identifiers"
        identifier = candidates[0]["id"]
        assert identifier != current["document_id"]
        document = admin.get_document(identifier)
        assert (
            document and document.raw["has_archive_version"] is True and len(document.content.strip()) > 10000
        )
        original = admin.client.get(BASE + f"/api/documents/{identifier}/download/?original=true")
        original.raise_for_status()
        digest = hashlib.sha256(original.content).hexdigest()
        originals = [
            p
            for p in Path("/home/pmglo/Documents/teste Kbase").iterdir()
            if p.is_file() and not p.is_symlink() and p.suffix.lower() == ".pdf"
        ]
        matching = [p for p in originals if file_digest(p) == digest]
        assert len(matching) == 1
        path = matching[0]
        state = {
            "prepared": False,
            "document_alias": "DOC-003",
            "pages": 83,
            "paperless_id": identifier,
            "original_sha256": digest,
            "original_path": str(path),
            "original_size": path.stat().st_size,
            "original_mtime_ns": path.stat().st_mtime_ns,
            "clone_document_before": document.raw,
            "fixture_before": admin.get_document(current["document_id"]).raw,
            "before_sql": counts(domain),
            "existing_synthetic_source_retired_only_in_qa": True,
        }
        save(STATE, state)
        # The original production archive is never contacted. Preserve its ACLs.
        response = admin.client.patch(
            BASE + f"/api/documents/{current['document_id']}/",
            json={
                "set_permissions": {
                    "view": {"users": [], "groups": []},
                    "change": {"users": [], "groups": []},
                }
            },
        )
        response.raise_for_status()
        response = admin.client.patch(
            BASE + f"/api/documents/{identifier}/",
            json={
                "owner": connection_config["allowed_owners"][0],
                "document_type": connection_config["allowed_document_types"][0],
                "tags": connection_config["required_tags"],
                "set_permissions": {
                    "view": {"users": [current["source_user"]], "groups": []},
                    "change": {"users": [], "groups": []},
                },
            },
        )
        response.raise_for_status()
    with closing(Paperless(BASE, current["source_token"])) as source:
        assert {row["id"] for row in source.objects("documents")} == {identifier}
        assert source.get_document(identifier).raw["has_archive_version"] is True
    state["prepared"] = True
    save(STATE, state)
    print(
        json.dumps(
            {
                "status": "PREPARED",
                "document_alias": "DOC-003",
                "pages": 83,
                "visible_sources": 1,
                "original_sha256_verified": True,
                "production_originals_or_acl_changed": False,
                "new_upload_or_ocr": False,
            }
        )
    )


def run():
    current, registry, domain = context()
    state = json.loads(STATE.read_text())
    assert state["prepared"]
    original = Path(state["original_path"])
    assert (
        original.stat().st_size == state["original_size"]
        and original.stat().st_mtime_ns == state["original_mtime_ns"]
    )
    assert file_digest(original) == state["original_sha256"], "Verify the unchanged original before inference"
    with closing(Paperless(BASE, current["source_token"])) as source:
        assert {row["id"] for row in source.objects("documents")} == {state["paperless_id"]}, (
            "The approved QA source must see exactly the prepared real document"
        )
        document = source.get_document(state["paperless_id"])
        assert document and document.raw["page_count"] == 83 and document.raw["has_archive_version"] is True
    target = DIRECTORY / "result.private.json"
    if target.exists() and json.loads(target.read_text()).get("status") == "PASS":
        print(json.dumps({"status": "ALREADY_PASSED", "new_inference": False}))
        return
    runner_file, verifier_file = DIRECTORY / "runner.token", DIRECTORY / "verifier.token"
    runner, verifier = credential(filename=str(runner_file)), credential(filename=str(verifier_file))
    binding = json.loads((PILOT / "home.binding.private.json").read_text())
    binding["domains"][domain.id].update(
        token_file=str(runner_file), verification_token_file=str(verifier_file)
    )
    binding_path = DIRECTORY / "binding.private.json"
    if binding_path.exists():
        assert json.loads(binding_path.read_text()) == binding
    else:
        save(binding_path, binding)
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(binding_path)
    # Refuse expired/wrong credentials before any consumer SQL/dispatch change.
    with PIFClient("https://pif.tailbdd92e.ts.net", runner, current["project"], timeout=30) as client:
        client.request("GET", "/v1/inventory")
    with PIFClient("https://pif.tailbdd92e.ts.net", verifier, current["project"], timeout=30) as client:
        baseline = json.loads((PILOT / "home.run.private.json").read_text())["run_id"]
        assert client.status(baseline)["state"] == "succeeded"
    started = time.monotonic()
    if "run_id" not in state:
        outcome = reconcile(registry, mode="pif")
        save(DIRECTORY / "first-reconcile.private.json", outcome)
        with connection(os.environ[registry.control_dsn_env]) as conn:
            dispatch = conn.execute(
                "SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC LIMIT 1",
                (domain.id,),
            ).fetchone()
        baseline = json.loads((PILOT / "home.run.private.json").read_text())["run_id"]
        assert dispatch and dispatch["pif_run_id"] != baseline and len(dispatch["prepared_sources"]) == 1
        state["run_id"] = dispatch["pif_run_id"]
        save(STATE, state)
    run_id = state["run_id"]
    print(
        json.dumps({"stage": "submitted_or_resumed", "run_id": run_id, "real_document_pages": 83}), flush=True
    )
    with PIFClient("https://pif.tailbdd92e.ts.net", runner, current["project"], timeout=30) as client:
        status = wait_existing(
            client,
            run_id,
            timeout=14400,
            observe=lambda value: print(json.dumps({"stage": "observed", **value}), flush=True),
        )
    save(DIRECTORY / "terminal.private.json", status)
    assert status["state"] == "succeeded" and status["attempt"] == 1
    outcome = reconcile(registry, mode="pif")
    save(DIRECTORY / "activated.private.json", outcome)
    assert outcome["pending_pif_runs"] == outcome["pending_sources"] == 0
    with PIFClient("https://pif.tailbdd92e.ts.net", verifier, current["project"], timeout=30) as client:
        audit = client.audit(run_id)
    save(DIRECTORY / "audit.private.json", audit)
    providers = []
    for event in audit:
        if (
            event.get("event") in ["inference_completed", "embedding_completed"]
            and event.get("body", {}).get("run_id") == run_id
        ):
            body = event["body"]
            metrics = body["metrics"]
            assert metrics["calls"] >= 1 and metrics["gpu_verified"] == 1 and metrics["gpu_size_vram"] > 0
            providers.append(
                {
                    "event": event["event"],
                    **{
                        key: body[key] for key in ["model_id", "model_revision", "release", "runtime_version"]
                    },
                    "metrics": metrics,
                }
            )
    assert {p["event"] for p in providers} == {"inference_completed", "embedding_completed"}
    with connection(domain.dsn()) as conn:
        source = conn.execute(
            "SELECT id,state FROM documents.sources WHERE paperless_id=%s", (state["paperless_id"],)
        ).fetchone()
        assert source and source["state"] == "active"
        source_id = source["id"]
        chunks = conn.execute(
            "SELECT count(*) AS n,min(page_no) AS first,max(page_no) AS last FROM documents.chunks WHERE source_id=%s",
            (source_id,),
        ).fetchone()
        vectors = conn.execute(
            "SELECT count(*) AS n,array_agg(DISTINCT vector_dims(e.embedding)) AS dims FROM search.chunk_embeddings e JOIN documents.chunks c ON c.id=e.chunk_id WHERE c.source_id=%s",
            (source_id,),
        ).fetchone()
        entities = conn.execute(
            "SELECT record_type,count(*) AS n FROM core.documented_entities WHERE source_id=%s GROUP BY record_type",
            (source_id,),
        ).fetchall()
        assert chunks["n"] > 1 and chunks["n"] == vectors["n"] and vectors["dims"] == [1024]
        assert 1 <= chunks["first"] <= chunks["last"] <= 83
        assert sum(row["n"] for row in entities) > 0
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM core.documented_entities WHERE source_id=%s AND (validation_state!='proposed' OR physical_page>83)",
                (source_id,),
            ).fetchone()["n"]
            == 0
        )
    after = counts(domain)
    assert after["duplicate_chunks"] == 0
    stable = reconcile(registry, mode="pif")
    assert stable["pending_pif_runs"] == 0 and counts(domain) == after
    original = Path(state["original_path"])
    assert (
        original.stat().st_size == state["original_size"]
        and original.stat().st_mtime_ns == state["original_mtime_ns"]
    )
    assert file_digest(original) == state["original_sha256"]
    result = {
        "status": "PASS",
        "document_alias": "DOC-003",
        "real_document_pages": 83,
        "run_id": run_id,
        "state": status["state"],
        "attempt": status["attempt"],
        "project": current["project"],
        "source_chunks": chunks["n"],
        "source_vectors": vectors["n"],
        "dimensions": vectors["dims"],
        "source_page_range": [chunks["first"], chunks["last"]],
        "typed_entities": {row["record_type"]: row["n"] for row in entities},
        "audit_transport": "official-SDK.audit-run-snapshot",
        "audit_events": len(audit),
        "provider_proof": providers,
        "sql_checked": True,
        "idempotent": True,
        "duplicate_chunks": 0,
        "original_sha256_and_mtime_unchanged": True,
        "production_archive_or_acl_changed": False,
        "data_promoted_to_production": False,
        "pipeline_ref_or_contract_changed": False,
        "elapsed_seconds": round(time.monotonic() - started, 3),
    }
    save(target, result)
    print(json.dumps(result), flush=True)


def verify_grounding():
    """Check persisted quotes against the exact persisted page-window bytes."""
    _, _, domain = context()
    state = json.loads(STATE.read_text())
    assert json.loads((DIRECTORY / "result.private.json").read_text())["status"] == "PASS"
    with connection(domain.dsn()) as conn:
        rows = conn.execute(
            """
            SELECT e.record_type,e.tableoid::regclass::text AS target,count(*) AS n,
                   count(*) FILTER (WHERE NOT EXISTS (
                       SELECT 1 FROM documents.chunks c
                       WHERE c.source_id=e.source_id AND c.page_no=e.physical_page
                         AND c.content_hash=e.source_hash
                         AND substring(c.content FROM e.evidence_start+1
                                       FOR e.evidence_end-e.evidence_start)=e.evidence_quote
                   ) OR e.extraction_run_id<>%s OR e.model_revision<>%s) AS invalid
            FROM core.documented_entities e
            WHERE e.paperless_document_id=%s
            GROUP BY e.record_type,e.tableoid
        """,
            (
                state["run_id"],
                "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
                state["paperless_id"],
            ),
        ).fetchall()
    assert rows and sum(row["invalid"] for row in rows) == 0
    result = {
        "status": "PASS",
        "run_id": state["run_id"],
        "entities_verified": sum(row["n"] for row in rows),
        "invalid_spans_or_lineage": 0,
        "persisted_tables": [dict(row) for row in rows],
        "new_inference": False,
        "semantic_quality_requires_review": True,
    }
    save(DIRECTORY / "grounding.private.json", result)
    print(json.dumps(result))


def main():
    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=["prepare", "run", "grounding"])
    a = p.parse_args()
    {"prepare": prepare, "run": run, "grounding": verify_grounding}[a.stage]()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            DIRECTORY / "error.private.json",
            {
                "error_type": type(exc).__name__,
                "traceback": traceback.format_exc(),
                "summary": getattr(exc, "summary", None),
            },
        )
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
