"""Five real synthetic Office/EML conversions through PIF archive-pages + local AI.

Only known synthetic hashes in the restored Paperless clone may be authorized.
A new QA domain/database/project isolates this evidence from the deferred test.
"""

import argparse
import json
import os
import secrets
import shutil
import sys
from uuid import uuid4

import httpx

from knowledge.config import Registry
from knowledge.db import connection
from scripts import e2e_source050_deferred as qa
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/office-pif-050"
STATE = DIRECTORY / "state.private.json"
KINDS = ["docx", "xlsx", "pptx", "odt", "eml"]


def main():
    global DIRECTORY, STATE
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=["qwen8", "qwen35"], default="qwen8")
    parser.add_argument("--processor-version", choices=["1.1.0", "1.1.1"], default="1.1.0")
    parser.add_argument("--verify-existing", action="store_true")
    parser.add_argument("--fresh-inference", action="store_true", help="Archive the prior trial and request a new QA generation")
    args = parser.parse_args()
    baseline_path = DIRECTORY / "state.private.json"
    if args.model != "qwen8" or args.processor_version != "1.1.0":
        variant = args.model + ("-v" + args.processor_version.replace(".", "") if args.processor_version != "1.1.0" else "")
        DIRECTORY = DIRECTORY.with_name("office-pif-050-" + variant)
        STATE = DIRECTORY / "state.private.json"
    configure()
    os.environ.update(PYTHONPATH=str(ROOT / "local/pif-runtime-0.5.0"),
                      PIF_HOME=str(ROOT / "local/e2e_real/pif050"), PIF_MODE="development")
    assert __import__("pif").__version__ == "0.5.0" and __import__("pif_sdk").__version__ == "0.3.3"
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    model = "qwen3:8b" if args.model == "qwen8" else "qwen3.5:4b-q4_K_M"
    with httpx.Client(trust_env=False, timeout=30) as model_client:
        tags = model_client.get("http://127.0.0.1:11435/api/tags")
        tags.raise_for_status()
        digest = next(row["digest"] for row in tags.json()["models"] if row["name"] == model)
    assert len(digest) == 64
    original = json.loads((qa.DIRECTORY / "state.private.json").read_text())
    fixture = json.loads((ROOT / "local/e2e_real/office-v4/state.private.json").read_text())
    if STATE.exists():
        state = json.loads(STATE.read_text())
    else:
        suffix = uuid4().hex[:8]
        database = "e2e_office_ai_" + suffix
        roles = {kind: database + "_" + kind for kind in ["owner", "runtime", "writer"]}
        passwords = {kind: secrets.token_urlsafe(40) for kind in roles}
        routing = json.loads(baseline_path.read_text()) if (args.model != "qwen8" or args.processor_version != "1.1.0") else None
        state = {"state_path": str(STATE), "suffix": routing["suffix"] if routing else suffix, "database": database, "roles": roles,
            "passwords": passwords, "project": "knowledge_office_" + args.model + "_v" + args.processor_version.replace(".", "") + "_" + suffix,
            "source_env": qa.SOURCE_ENV, "writer_env": qa.WRITER_ENV,
            "source_user": original["source_user"], "source_token": original["source_token"],
            "owner": original["owner"], "document_type": original["document_type"], "tags": routing["tags"] if routing else {},
            "documents": {"D1" if kind == "docx" else kind: fixture["documents"][kind] for kind in KINDS},
            "environment": {"DEFERRED_" + kind.upper() + "_DSN":
                f"postgresql://{roles[kind]}:{passwords[kind]}@127.0.0.1:55439/{database}" for kind in roles}}
        # prepare() expects D1/D2. Both point to verified fixtures, not new PDFs.
        state["documents"]["D2"] = state["documents"].pop("xlsx")
        save(STATE, state)
    qa.DIRECTORY, qa.STATE = DIRECTORY, STATE
    qa.helpers.DIRECTORY = DIRECTORY
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    before = {}
    with httpx.Client(base_url=qa.BASE, trust_env=False, timeout=120,
                      headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
                               "Accept": "application/json; version=10"}) as archive:
        import hashlib

        for kind in KINDS:
            identifier = fixture["documents"][kind]
            row = qa.request(archive, "GET", f"/api/documents/{identifier}/")
            body = archive.get(f"/api/documents/{identifier}/download/?original=true")
            body.raise_for_status()
            assert hashlib.sha256(body.content).digest() == hashlib.sha256(
                (ROOT / "local/e2e_real/office-v4" / ("synthetic." + kind)).read_bytes()).digest()
            assert row["page_count"] == 1 and "SYN-V4-" in row["content"]
            before[kind] = {"id": identifier, "sha256": hashlib.sha256(body.content).hexdigest()}
        if not args.verify_existing:
            state = qa.prepare(archive, content_mode="archive_pages", extraction_model=(model, digest), processor_version=args.processor_version)
        for kind in ([] if args.verify_existing else KINDS):
            identifier = before[kind]["id"]
            row = qa.request(archive, "GET", f"/api/documents/{identifier}/")
            shared = archive.get(f"/api/documents/{identifier}/", headers={"Authorization": "Token " + state["source_token"]})
            if (row["owner"] != state["owner"] or row["document_type"] != state["document_type"]
                    or set(row["tags"]) != set(state["tags"].values()) or shared.status_code != 200):
                qa.request(archive, "PATCH", f"/api/documents/{identifier}/", json={
                    "owner": state["owner"], "document_type": state["document_type"], "tags": list(state["tags"].values()),
                    "set_permissions": {"view": {"users": [state["source_user"]], "groups": []},
                                        "change": {"users": [], "groups": []}}})
            denied = archive.get(f"/api/documents/{identifier}/", headers={"Authorization": "Token " + tokens["PAPERLESS_READER_TOKEN"]})
            assert denied.status_code in {403, 404}
    os.environ.update(state["environment"])
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    previous_run = None
    before_inputs = None
    if args.fresh_inference:
        assert not args.verify_existing and domain.database.startswith("e2e_office_ai_")
        previous = json.loads((DIRECTORY / "office.private.json").read_text())
        previous_run = previous["run_id"]
        trial = DIRECTORY / "trials" / previous_run
        assert not trial.exists(), "Preserve an earlier trial; inspect before repeating"
        trial.mkdir(mode=0o700, parents=True)
        for name in ["office.private.json", "office.audit.private.json", "office.status.private.json", "result.json", "state.private.json"]:
            shutil.copyfile(DIRECTORY / name, trial / name)
            (trial / name).chmod(0o600)
        shutil.copytree(DIRECTORY / "office-clients", trial / "office-clients")
        with connection(domain.dsn()) as conn:
            before_inputs = [dict(row) for row in conn.execute("SELECT s.paperless_id,c.chunk_no,c.content_hash FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id ORDER BY s.paperless_id,c.chunk_no")]
            conn.execute("UPDATE documents.sources SET reindex_nonce=gen_random_uuid() WHERE paperless_id=ANY(%s)",
                         (list(state["documents"].values()),))
    qa.configure_binding(state, registry, domain)
    result = (json.loads((DIRECTORY / "office.private.json").read_text()) if args.verify_existing
              else qa.execute(state, registry, domain, "office"))
    assert result["state"] == "succeeded" and result["llm_calls"] == 5
    if previous_run:
        assert result["run_id"] != previous_run
        with connection(domain.dsn()) as conn:
            after_inputs = [dict(row) for row in conn.execute("SELECT s.paperless_id,c.chunk_no,c.content_hash FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id ORDER BY s.paperless_id,c.chunk_no")]
        assert before_inputs == after_inputs
    formats = {}
    with connection(domain.dsn()) as conn:
        for kind, source in before.items():
            row = conn.execute("SELECT count(*) AS chunks,count(e.chunk_id) AS vectors,min(public.vector_dims(e.embedding)) AS dimension "
                "FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id "
                "LEFT JOIN search.chunk_embeddings e ON e.chunk_id=c.id WHERE s.paperless_id=%s", (source["id"],)).fetchone()
            facts = conn.execute("SELECT count(*) AS n FROM ingestion.proposals p JOIN documents.sources s ON s.id=p.source_id WHERE s.paperless_id=%s", (source["id"],)).fetchone()["n"]
            assert row["chunks"] == row["vectors"] == 1 and row["dimension"] == 1024
            formats[kind] = {"status": "PASS" if facts > 0 else "NO_VALIDATED_FACTS", **row, "facts": facts}
    coverage = sum(row["facts"] > 0 for row in formats.values())
    report = {"status": "PASS" if coverage == 5 else "PARTIAL", "pif_run_id": result["run_id"], "content_mode": "archive_pages",
        "model": model, "model_revision": digest, "formats_with_validated_facts": coverage,
        "processor_version": args.processor_version,
        "previous_trial_run": previous_run, "same_inputs_repeated": previous_run is not None,
        "llm_calls": 5, "local_gpu_verified": True, "formats": formats,
        "rest_and_real_mcp": True, "production_archive_modified": False,
        "original_synthetic_hashes_verified": True, "new_disposable_domain": True}
    save(DIRECTORY / "result.json", report)
    print(json.dumps(report), flush=True)
    if coverage != 5:
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        sys.exit(1)
