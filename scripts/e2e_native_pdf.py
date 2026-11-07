"""Real native two-page PDF -> PIF0.4.1 -> GPU AI -> typed SQL, isolated domain.

Only creates synthetic fixtures and a fresh database in the existing QA cluster.
The restricted real-document domain and its activation are not changed.
"""

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
import time
from uuid import uuid4

import httpx
from reportlab.pdfgen import canvas

from knowledge.auth import Principal
from knowledge.config import Registry
from knowledge.db import connection
from knowledge.query import QueryService
from knowledge.sync import reconcile
from scripts.e2e_generic_prepare import PROCESSOR_VERSION
from scripts.e2e_generic_prepare import STATE as GENERIC_STATE
from scripts.e2e_generic_run import counts
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure
from scripts.qa_guard import require_legacy_archive_available

DIRECTORY = ROOT / "local/e2e_real"
FIXTURE = DIRECTORY / "native_fixture.private.json"
STATE = DIRECTORY / "generic_native.private.json"


def command(*args, environment=None):
    result = subprocess.run([sys.executable, *args], env=environment, capture_output=True, timeout=480)
    save(DIRECTORY / "native_operator.private.json", {
        "returncode": result.returncode,
        "stdout": result.stdout.decode(errors="replace"),
        "stderr": result.stderr.decode(errors="replace"),
    })
    if result.returncode:
        raise RuntimeError("Native PDF operator step failed; evidence remains private")


def fixture():
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    baseline = json.loads(GENERIC_STATE.read_text())
    with httpx.Client(base_url="http://127.0.0.1:18080", trust_env=False, timeout=90,
                      headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
                               "Accept": "application/json; version=10"}) as client:
        if FIXTURE.exists():
            state = json.loads(FIXTURE.read_text())
        else:
            state = {"title": "Acceptance synthetic native " + uuid4().hex[:10]}
            stream = io.BytesIO()
            pdf = canvas.Canvas(stream)
            for lines in [
                ["DOCUMENTO INTEIRAMENTE SINTETICO", "O telescópio Boreal-120 tem abertura de 120 mm."],
                ["DOCUMENTO INTEIRAMENTE SINTETICO", "O telescópio Boreal-120 utiliza montagem azimutal.", "A garantia do Boreal-120 é de 24 meses."],
            ]:
                pdf.setFont("Helvetica", 14)
                for index, line in enumerate(lines):
                    pdf.drawString(40, 780 - index * 35, line)
                pdf.showPage()
            pdf.save()
            payload = stream.getvalue()
            path = DIRECTORY / "native_fixture.private.pdf"
            path.write_bytes(payload)
            path.chmod(0o600)
            state["sha256"] = hashlib.sha256(payload).hexdigest()
            save(FIXTURE, state)
        if not state.get("document_id"):
            if not state.get("task_id"):
                response = client.post("/api/documents/post_document/", data={"title": state["title"]},
                                       files={"document": ("synthetic-native.pdf", (DIRECTORY / "native_fixture.private.pdf").read_bytes(), "application/pdf")})
                response.raise_for_status()
                state["task_id"] = response.json()
                save(FIXTURE, state)
            for _ in range(180):
                response = client.get("/api/tasks/", params={"task_id": state["task_id"]})
                response.raise_for_status()
                tasks = response.json()["results"]
                if tasks and tasks[0]["status"] == "failure":
                    raise RuntimeError("Native synthetic import failed")
                if tasks and tasks[0]["status"] == "success":
                    state["document_id"] = tasks[0]["result_data"]["document_id"]
                    save(FIXTURE, state)
                    break
                time.sleep(1)
            else:
                raise RuntimeError("Native import deadline exceeded")
        identifier = state["document_id"]
        reference = client.get(f"/api/documents/{baseline['prepared']['paperless_id']}/").json()
        users = json.loads((ROOT / "local/paperless-fixtures.json").read_text())["users"]
        response = client.patch(f"/api/documents/{identifier}/", json={
            "owner": reference["owner"], "document_type": reference["document_type"], "tags": reference["tags"],
            "set_permissions": {"view": {"users": [users["kb-reader"], users["kb-sync"]], "groups": []},
                                "change": {"users": [], "groups": []}},
        })
        response.raise_for_status()
        assert response.json()["page_count"] == 2
        response = client.get(f"/api/documents/{identifier}/metadata/")
        response.raise_for_status()
        assert response.json()["has_archive_version"] is False
        response = client.get(f"/api/documents/{identifier}/download/?original=true")
        response.raise_for_status()
        assert hashlib.sha256(response.content).hexdigest() == state["sha256"]
    return state


def main():
    require_legacy_archive_available(ROOT)
    configure()
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--cleanup", action="store_true", help="Retain synthetic fixture unapproved and retract its derivatives")
    cleanup = parser.parse_args().cleanup
    source = json.loads(FIXTURE.read_text()) if cleanup else fixture()
    current = json.loads(STATE.read_text()) if STATE.exists() else {}
    if not current.get("pif_token") or current.get("processor_release") != f"knowledge.document-ai@{PROCESSOR_VERSION}":
        command("-m", "scripts.e2e_generic_prepare", "--original-pages", "--isolated-name", "generic_native",
                "--document-id", str(source["document_id"]))
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    os.environ["PIF_NATIVE_CONTROL_TOKEN"] = state["pif_token"]
    binding = DIRECTORY / "native-bindings.private.json"
    save(binding, {"version": 1, "domains": {state["domain"]["id"]: {
        "endpoint": "http://127.0.0.1:18765", "token_env": "PIF_NATIVE_CONTROL_TOKEN",
        "paperless_token_env": "PIF_GENERIC_PAPERLESS_TOKEN", "project": state["project"],
        "pipeline_template": state["pipeline"], "processor_release": state["processor_release"],
        "model_revision": state["model_revision"],
    }}})
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(binding)
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    registry = registry.model_copy(update={"domains": [domain]})
    before = counts(domain)

    def sync():
        for _ in range(100):
            result = reconcile(registry, mode="pif")
            if result["status"] != "already_running":
                return result
            time.sleep(0.1)
        raise RuntimeError("QA reconciler lock deadline exceeded")

    def process():
        result = sync()
        if not result["pending_pif_runs"]:
            return result
        environment = {key: os.environ[key] for key in ["PATH", "PYTHONPATH", "PIF_HOME", "LANG", "LC_ALL"] if key in os.environ}
        environment.update({key: value for key, value in state["environment"].items()
                            if key in {"PIF_GENERIC_SINK_DSN", "PIF_GENERIC_PAPERLESS_TOKEN"}})
        command("-m", "pif.cli", "worker", "--once", environment=environment)
        return sync()

    if cleanup:
        tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
        with httpx.Client(base_url="http://127.0.0.1:18080", trust_env=False, timeout=90,
                          headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"]}) as client:
            response = client.get("/api/tags/?page_size=100")
            response.raise_for_status()
            review = next(row["id"] for row in response.json()["results"] if row["name"] == "Rever/Indexacao")
            response = client.patch(f"/api/documents/{source['document_id']}/", json={"tags": [review]})
            response.raise_for_status()
        result = process()
        assert result["pending_pif_runs"] == 0
        with connection(domain.dsn()) as conn:
            assert conn.execute("SELECT count(*) AS n FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id WHERE s.paperless_id=%s", (source["document_id"],)).fetchone()["n"] == 0
        output = {"native_fixture_retained_unapproved": True, "pif_retraction": True, "after": counts(domain),
                  "original_file_deleted": False, "other_domains_modified": False}
        save(DIRECTORY / "native_cleanup.json", output)
        print(json.dumps(output), flush=True)
        return
    result = process()
    assert result["pending_pif_runs"] == 0
    after = counts(domain)
    with connection(domain.dsn()) as conn:
        pages = conn.execute("SELECT c.page_no FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id WHERE s.paperless_id=%s ORDER BY c.page_no", (source["document_id"],)).fetchall()
        assert [row["page_no"] for row in pages] == [1, 2]
        facts = conn.execute("SELECT p.evidence FROM ingestion.proposals p JOIN documents.sources s ON s.id=p.source_id WHERE s.paperless_id=%s", (source["document_id"],)).fetchall()
        assert any(row["evidence"]["page"] == 2 for row in facts)
        assert conn.execute("SELECT min(public.vector_dims(embedding)) AS low,max(public.vector_dims(embedding)) AS high FROM search.chunk_embeddings").fetchone() == {"low": 1024, "high": 1024}
        receipts = conn.execute("SELECT count(*) AS n FROM public.pif_receipts").fetchone()["n"]
        assert receipts == 3
    from pif_sdk import PIFClient

    with connection(os.environ[registry.control_dsn_env]) as conn:
        run_id = conn.execute("SELECT pif_run_id FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC LIMIT 1", (domain.id,)).fetchone()["pif_run_id"]
    with PIFClient("http://127.0.0.1:18765", state["pif_token"], state["project"]) as client:
        events = [row for row in client.request("GET", "/v1/logs") if row.get("body", {}).get("run_id") == run_id]
    save(DIRECTORY / "native_audit.private.json", events)
    inference = next(row["body"] for row in events if row["event"] == "inference_completed")
    embedding = next(row["body"] for row in events if row["event"] == "embedding_completed")
    assert inference["metrics"]["gpu_verified"] == embedding["metrics"]["gpu_verified"] == 1
    again = sync()
    assert again["pending_pif_runs"] == 0 and counts(domain) == after
    service = QueryService(registry, Principal("native-proof", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_GENERIC_QUERY_TOKEN"))
    for mode in ["lexical", "semantic", "hybrid"]:
        rows = service.search(domain.id, "montagem azimutal", mode=mode)
        assert any(row["paperless_document_id"] == source["document_id"] and row["page"] == 2 for row in rows)
    output = {"pif_version": "0.4.1", "pif_run_id": run_id, "processor": state["processor_release"], "original_without_archive": True,
              "before": before, "after": after, "physical_pages_verified": [1, 2],
              "facts_on_page_two": True, "three_search_modes": True, "idempotent": True,
              "sql_receipts": receipts,
              "llm": {key: inference[key] for key in ["model_id", "model_revision", "runtime_version", "metrics"]},
              "embeddings": {key: embedding[key] for key in ["model_id", "model_revision", "runtime_version", "metrics"]},
              "existing_postgresql_only": True, "real_private_domain_modified": False}
    save(DIRECTORY / "native_pdf.json", output)
    print(json.dumps(output), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "native_error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
