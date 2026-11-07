"""Real file-version replacement through Paperless and PIF, fresh synthetic PDF.

Creates its own fixture; final classification retains it for inspection but
excludes it from knowledge. Existing originals and documents are never edited.
"""

import hashlib
import io
import json
import os
import subprocess
import sys
import time
from uuid import uuid4

import httpx
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from knowledge.auth import Principal
from knowledge.config import Registry
from knowledge.db import connection
from knowledge.query import QueryService
from knowledge.sync import reconcile
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure
from scripts.qa_guard import require_legacy_archive_available


def pdf(text):
    stream = io.BytesIO()
    document = canvas.Canvas(stream, pagesize=A4)
    document.setFont("Helvetica", 12)
    for index, line in enumerate(text):
        document.drawString(45, 780 - index * 30, line)
    document.save()
    return stream.getvalue()


def main():
    require_legacy_archive_available(ROOT)
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    os.environ["PIF_GENERIC_CONTROL_TOKEN"] = state["pif_token"]
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(ROOT / "local/e2e_real/generic-bindings.private.json")
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    registry = registry.model_copy(update={"domains": [domain]})
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    service = QueryService(
        registry,
        Principal(
            "version-test", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_GENERIC_QUERY_TOKEN"
        ),
    )
    environment = {
        k: os.environ[k] for k in ["PATH", "PYTHONPATH", "PIF_HOME", "LANG", "LC_ALL"] if k in os.environ
    }
    environment.update(
        {
            k: v
            for k, v in state["environment"].items()
            if k in {"PIF_GENERIC_SINK_DSN", "PIF_GENERIC_PAPERLESS_TOKEN"}
        }
    )
    root = ROOT / "local/e2e_real"
    marker1, marker2 = ["SYNVERSION" + uuid4().hex[:12].upper() for _ in range(2)]
    versions = [
        pdf(
            [
                "DOCUMENTO INTEIRAMENTE SINTETICO",
                "O telescopio tem o modelo " + marker,
                "A abertura documentada e de 90 mm.",
            ]
        )
        for marker in [marker1, marker2]
    ]

    def reconcile_when_available():
        deadline = time.monotonic() + 30
        while True:
            result = reconcile(registry, mode="pif")
            if result["status"] != "already_running":
                return result
            if time.monotonic() > deadline:
                raise RuntimeError("Project reconciler lock deadline exceeded")
            time.sleep(0.1)

    def process():
        result = reconcile_when_available()
        assert result["pending_pif_runs"] == 1
        worker = subprocess.run(
            [sys.executable, "-m", "pif.cli", "worker", "--once"],
            env=environment,
            capture_output=True,
            timeout=480,
        )
        save(
            root / "version_worker.private.json",
            {
                "returncode": worker.returncode,
                "stdout": worker.stdout.decode(errors="replace"),
                "stderr": worker.stderr.decode(errors="replace"),
            },
        )
        result = reconcile_when_available()
        assert result["processed"] > 0 and result["pending_pif_runs"] == 0

    document_id = None
    result = {"fresh_synthetic_document_only": True}
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=90,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        tags = {r["name"]: r["id"] for r in client.get("/api/tags/?page_size=100").json()["results"]}
        reference = client.get(f"/api/documents/{state['prepared']['paperless_id']}/").json()
        title = "Acceptance synthetic version " + uuid4().hex[:10]
        try:
            response = client.post(
                "/api/documents/post_document/",
                data={"title": title},
                files={"document": ("synthetic-version.pdf", versions[0], "application/pdf")},
            )
            response.raise_for_status()
            task_id = response.json()
            for _ in range(180):
                tasks = client.get("/api/tasks/", params={"task_id": task_id}).json()["results"]
                if tasks and tasks[0]["status"] == "success":
                    document_id = tasks[0]["result_data"]["document_id"]
                    break
                if tasks and tasks[0]["status"] == "failure":
                    raise RuntimeError("Synthetic version fixture consumption failed")
                time.sleep(1)
            assert document_id
            save(
                root / "version_recovery.private.json",
                {"document_id": document_id, "marker1": marker1, "marker2": marker2},
            )
            users = json.loads((ROOT / "local/paperless-fixtures.json").read_text())["users"]
            approved_tags = [
                tags[name] for name in [*domain.route.require_all_tags, domain.route.approval_tag]
            ]

            def classify(approved):
                client.patch(
                    f"/api/documents/{document_id}/",
                    json={
                        "owner": domain.route.approved_owner_ids[0],
                        "document_type": reference["document_type"],
                        "tags": approved_tags if approved else [tags["Rever/Indexacao"]],
                        "set_permissions": {
                            "view": {"users": [users["kb-reader"], users["kb-sync"]], "groups": []},
                            "change": {"users": [], "groups": []},
                        },
                    },
                ).raise_for_status()

            classify(True)
            process()
            assert service.search(domain.id, marker1, mode="lexical")
            response = client.post(
                f"/api/documents/{document_id}/update_version/",
                files={"document": ("synthetic-version2.pdf", versions[1], "application/pdf")},
            )
            response.raise_for_status()
            for _ in range(180):
                current = client.get(f"/api/documents/{document_id}/").json()
                if marker2 in current["content"]:
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Synthetic version OCR deadline exceeded")
            assert service.search(domain.id, marker1, mode="lexical") == []
            result["old_version_hidden_before_reconcile"] = True
            classify(True)
            process()
            assert service.search(domain.id, marker1, mode="lexical") == []
            assert service.search(domain.id, marker2, mode="hybrid")
            with connection(domain.dsn()) as conn:
                rows = conn.execute(
                    "SELECT content FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id WHERE s.paperless_id=%s",
                    (document_id,),
                ).fetchall()
                assert (
                    rows
                    and all(marker1 not in r["content"] for r in rows)
                    and any(marker2 in r["content"] for r in rows)
                )
                assert (
                    conn.execute(
                        "SELECT count(*) AS n FROM documents.sources WHERE paperless_id=%s", (document_id,)
                    ).fetchone()["n"]
                    == 1
                )
            response = client.get(f"/api/documents/{document_id}/download/?original=true")
            response.raise_for_status()
            assert hashlib.sha256(response.content).digest() == hashlib.sha256(versions[1]).digest()
            result.update(
                new_file_version_indexed_by_pif=True,
                sql_old_text_absent=True,
                no_duplicate_source=True,
                new_original_hash_matches=True,
            )
            save(root / "generic_version_progress.private.json", result)
        finally:
            if document_id:
                classify(False)
                process()
                result["fixture_retained_excluded_from_knowledge"] = True
    save(root / "generic_version.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/version_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "version_error.private.json",
                }
            )
        )
        raise SystemExit(1)
