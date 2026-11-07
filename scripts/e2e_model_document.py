"""Compare local candidates through the real PIF on the unchanged real corpus.

Fresh restricted domains on the existing QA PostgreSQL only. No Paperless ACL,
classification, original file, existing projection or PIF core is modified.
All source text, outputs and full diagnostics remain private on this machine.
"""

import argparse
import copy
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import psycopg
from pif_sdk import PIFClient
from psycopg import sql

from knowledge.adapters import adapter
from knowledge.auth import Principal
from knowledge.config import Domain, Registry
from knowledge.db import connection, migrate
from knowledge.paperless import Paperless
from knowledge.query import QueryService
from knowledge.sync import reconcile, register_domains
from scripts.e2e_pif_prepare import pif, save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.e2e_pif_run import sql_counts
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT, configure

CANDIDATES = {
    "gemma4": ("gemma4:e2b-it-q4_K_M", "b37049369adfe3d2b653af0ab301a062ca5cbe96ace6aa0d3f2559ee9b563fc2"),
    "qwen3-vl": ("qwen3-vl:4b-instruct-q4_K_M", "84f7ed8042fa7cdbd902f7dcb7d0370e032095047cc3244179f263b77b5bc318"),
}


def provision(state, domain):
    parameters = psycopg.conninfo.conninfo_to_dict(LAB_ADMIN)
    assert parameters["host"] == "127.0.0.1" and parameters["port"] == "55439"
    with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
        for kind, role in state["roles"].items():
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
            if not exists:
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(
                    sql.Identifier(role), sql.Literal(state["passwords"][kind])))
                state.setdefault("created_roles", []).append(role)
                save(Path(state["state_path"]), state)
            elif role not in state.get("created_roles", []):
                raise RuntimeError("Refuse to take over an existing role")
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (domain.database,)).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(domain.database), sql.Identifier(state["roles"]["owner"])))
            state["database_created"] = True
            save(Path(state["state_path"]), state)
        elif not state.get("database_created"):
            raise RuntimeError("Refuse to alter an existing database")
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(domain.database)))
        for role in state["roles"].values():
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(domain.database), sql.Identifier(role)))
    parameters["dbname"] = domain.database
    with psycopg.connect(psycopg.conninfo.make_conninfo(**parameters)) as conn:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    migrate(domain.dsn(True), domain.database, adapter(domain.adapter).migrations(), namespace=domain.adapter)
    with connection(domain.dsn(True)) as conn:
        runtime, writer = [sql.Identifier(state["roles"][name]) for name in ["runtime", "writer"]]
        schemas = ["documents", "search", "ingestion", "audit"] + (["core"] if domain.adapter == "home" else [])
        for schema in schemas:
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), runtime))
            conn.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(schema), runtime))
            conn.execute(sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(sql.Identifier(schema), runtime))
        conn.execute(sql.SQL("REVOKE UPDATE,DELETE ON audit.events FROM {}").format(runtime))
        conn.execute(sql.SQL("REVOKE ALL ON public.knowledge_migrations FROM {}").format(runtime))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(runtime))
        conn.execute(sql.SQL("GRANT SELECT ON public.pif_receipts TO {}").format(runtime))
        for schema in ["public", "documents", "search", "ingestion"] + (["core"] if domain.adapter == "home" else []):
            conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(schema)))
            conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), writer))
        tables = ["documents.chunks", "search.chunk_embeddings"]
        tables += (["ingestion.ai_pending_entities", *[
            "core.documented_" + name for name in ["rooms", "materials", "equipment", "energy", "maintenance", "relations"]
        ]] if domain.adapter == "home" else ["ingestion.proposals"])
        for name in tables:
            conn.execute(sql.SQL("GRANT SELECT,INSERT,DELETE ON {} TO {}").format(sql.Identifier(*name.split(".")), writer))
        conn.execute(sql.SQL("GRANT SELECT ON search.embedding_models TO {}").format(writer))
        conn.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE ON public.pif_receipts TO {}").format(writer))


def replace(value, references):
    if isinstance(value, dict):
        return {key: replace(item, references) for key, item in value.items()}
    if isinstance(value, list):
        return [replace(item, references) for item in value]
    return references.get(value, value) if isinstance(value, str) else value


def prepare(key, original):
    model, digest = CANDIDATES[key]
    directory = ROOT / "local/e2e_real/model-document" / key
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / "state.private.json"
    if path.exists():
        state = json.loads(path.read_text())
    else:
        database = "e2e_model_" + key.replace("-", "_") + "_" + uuid4().hex[:8]
        roles = {name: database + "_" + name for name in ["owner", "runtime", "writer"]}
        passwords = {name: secrets.token_urlsafe(40) for name in roles}
        prefix = "E2E_MODEL_" + key.replace("-", "_").upper()
        runtime_env, owner_env, writer_env, source_env, token_env = [prefix + suffix for suffix in ["_DATABASE_URL", "_MIGRATION_URL", "_SINK_DSN", "_SOURCE_TOKEN", "_CONTROL_TOKEN"]]
        environment = {
            variable: psycopg.conninfo.make_conninfo(host="127.0.0.1", port="55439", dbname=database, user=roles[kind], password=passwords[kind])
            for variable, kind in [(runtime_env, "runtime"), (owner_env, "owner"), (writer_env, "writer")]
        }
        environment[source_env] = original["private_paperless_token"]
        environment.update(KNOWLEDGE_OLLAMA_BASE="http://127.0.0.1:11435", E2E_CANDIDATE_OLLAMA_BASE="http://127.0.0.1:11436")
        data = copy.deepcopy(original["domain"])
        data.update(id=database, database=database, dsn_env=runtime_env, migration_dsn_env=owner_env, route_revision=1)
        data["answer_model"].update(model=model, revision=digest, endpoint_env="E2E_CANDIDATE_OLLAMA_BASE")
        state = {"state_path": str(path), "database": database, "roles": roles, "passwords": passwords,
                 "domain": data, "environment": environment, "project": "knowledge_compare_" + key.replace("-", "_"),
                 "model": model, "model_revision": digest, "writer_env": writer_env, "source_env": source_env,
                 "token_env": token_env}
        save(path, state)
    os.environ.update(state["environment"])
    domain = Domain.model_validate(state["domain"])
    provision(state, domain)
    registry = Registry.load()
    with connection(os.environ[registry.control_dsn_env]) as conn:
        active = conn.execute("SELECT configuration FROM domains WHERE enabled=true AND id<>%s", (domain.id,)).fetchall()
    registry = registry.model_copy(update={"domains": [Domain.model_validate(row["configuration"]) for row in active] + [domain],
                                          "sync_token_env": state["source_env"]})
    register_domains(registry)
    source = Paperless(os.environ[registry.paperless_api_env], original["private_paperless_token"])
    try:
        document = source.get_document(original["prepared"]["paperless_id"])
        assert document and document.fingerprint == original["prepared"]["fingerprint"]
        assert document.metadata_revision == original["prepared"]["metadata_revision"]
        assert {row["id"] for row in source.objects("documents")} == {document.id}
    finally:
        source.close()
    if state.get("prepared_configuration"):
        return state, registry.model_copy(update={"domains": [domain]}), directory
    pif("project", "add", state["project"])
    references = {}
    for file in sorted((ROOT / "local/e2e_real/pif040-config" / original["project"]).glob("*.json")):
        value = json.loads(file.read_text())
        if "driver" not in value:
            continue
        driver = value["driver"]
        reference = {"paperless": "source", "postgres": "sink", "llm": "llm", "embedding": "embedding"}[driver]
        references[value["ref"]] = "ref:" + reference
        value["ref"] = "ref:" + reference
        if driver == "paperless":
            value["secret_ref"] = "env:" + state["source_env"]
        elif driver == "postgres":
            value["secret_ref"] = "env:" + state["writer_env"]
        elif driver == "llm":
            value["config"].update(model=model, model_digest="sha256:" + digest, endpoint="http://127.0.0.1:11436")
        target = directory / (reference + ".private.json")
        save(target, value)
        pif("connections", "add", str(target), "--project", state["project"])
    assert len(references) == 4
    template = replace(copy.deepcopy(original["pipeline_definition"]), references)
    template.update(project_id=state["project"], pipeline_id="model-document-comparison", revision=1)
    assert template["processors"][0]["with"]["chunk_size"] == 1600
    for step in template["processors"]:
        release = step["use"]
        description = pif("processor", "describe", release, "--project", original["project"])
        manifest = description["manifest"]
        wheel = ROOT / "processors/home_ai/dist" / manifest["artifact"]["package"]
        assert hashlib.sha256(wheel.read_bytes()).hexdigest() == manifest["artifact"]["sha256"]
        manifest_path = directory / (manifest["id"].split(".")[-1] + ".manifest.json")
        save(manifest_path, manifest)
        # The official CLI resolves the lock relative to the manifest, not the
        # wheel; preserve the reviewed lock from the deployed immutable artifact.
        import shutil

        lock = ROOT / "local/e2e_real/pif/artifacts" / manifest["artifact"]["sha256"] / "requirements.lock"
        assert hashlib.sha256(lock.read_bytes()).hexdigest() == description["lock_hash"]
        shutil.copy2(lock, directory / "requirements.lock")
        pif("processor", "publish", str(wheel), "--manifest", str(manifest_path), "--project", state["project"])
        pif("processor", "approve", release, "--project", state["project"])
        pif("processor", "deploy", release, "--project", state["project"])
    state["pif_token"] = pif("identity", "issue", "--name", "local-model-comparison", "--project", state["project"],
        *[item for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"] for item in ["--scope", scope]],
        *[item for ref in references.values() for item in ["--connection", ref]])["token"]
    state.update(pipeline=template, processor_release=original["processor_release"], prepared_configuration=True)
    save(path, state)
    return state, registry.model_copy(update={"domains": [domain]}), directory


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=list(CANDIDATES), required=True)
    key = parser.parse_args().model
    configure()
    original = json.loads(PRIVATE_STATE.read_text())
    os.environ.update(original["environment"])
    baseline = Domain.model_validate(original["domain"])
    baseline_before = sql_counts(baseline, original["prepared"]["source_id"])
    state, registry, directory = prepare(key, original)
    domain = registry.domains[0]
    os.environ[state["token_env"]] = state["pif_token"]
    binding = directory / "binding.private.json"
    save(binding, {"version": 1, "domains": {domain.id: {
        "endpoint": "http://127.0.0.1:18765", "token_env": state["token_env"], "paperless_token_env": state["source_env"],
        "project": state["project"], "pipeline_template": state["pipeline"],
        "processor_release": state["processor_release"], "model_revision": state["model_revision"],
    }}})
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(binding)
    from knowledge.pif_delivery import PreparedSource

    def source_id():
        with connection(domain.dsn()) as conn:
            row = conn.execute("SELECT id FROM documents.sources WHERE paperless_id=%s", (original["prepared"]["paperless_id"],)).fetchone()
        return str(row["id"]) if row else "00000000-0000-0000-0000-000000000000"

    before = sql_counts(domain, source_id())
    if "first_before" not in state:
        state["first_before"] = before
        save(Path(state["state_path"]), state)
    started = time.monotonic()
    result = reconcile(registry, mode="pif")
    assert result["status"] != "already_running"
    with connection(os.environ[registry.control_dsn_env]) as conn:
        dispatch = conn.execute("SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC LIMIT 1", (domain.id,)).fetchone()
    prepared = PreparedSource(**dispatch["prepared_sources"][0])
    run_id = dispatch["pif_run_id"]
    with PIFClient("http://127.0.0.1:18765", state["pif_token"], state["project"], timeout=30) as client:
        if result["pending_pif_runs"]:
            service = QueryService(registry, Principal("pending-check", frozenset({domain.id}), frozenset({"read"}), state["source_env"]))
            assert service.search(domain.id, "pavimento", mode="lexical") == []
            environment = {name: os.environ[name] for name in ["PATH", "PYTHONPATH", "PIF_HOME", "PIF_MODE", "LANG", "LC_ALL"] if name in os.environ}
            environment.update({name: state["environment"][name] for name in [state["source_env"], state["writer_env"]]})
            print(json.dumps({"event": "candidate_real_pif_submitted", "model": state["model"], "run_id": run_id}), flush=True)
            completed = subprocess.run([sys.executable, "-m", "pif.cli", "worker", "--once"], env=environment, capture_output=True, timeout=5000)
            save(directory / "worker.private.json", {"returncode": completed.returncode, "stdout": completed.stdout.decode(errors="replace"), "stderr": completed.stderr.decode(errors="replace")})
        status = client.status(run_id)
        events = [row for row in client.request("GET", "/v1/logs") if row.get("body", {}).get("run_id") == run_id]
        save(directory / "audit.private.json", events)
        if status["state"] != "succeeded":
            failure = {"model": state["model"], "pif_run_id": run_id, "state": status["state"], "error_code": status.get("error"), "activated": False}
            save(directory / "result.private.json", failure)
            print(json.dumps(failure), flush=True)
            if status["state"] in {"queued", "retrying"}:
                client.cancel(run_id)
            raise RuntimeError("Candidate failed closed; do not retry blindly or change source selection")
        activation = reconcile(registry, mode="pif")
        assert activation["pending_pif_runs"] == 0
        after = sql_counts(domain, prepared.source_id)
        assert after["chunks"] == after["vectors"] == 144 and sum(after["typed"].values()) > 0
        with connection(domain.dsn()) as conn:
            candidate_chunks = conn.execute("SELECT page_no,chunk_no,content_hash FROM documents.chunks ORDER BY page_no,chunk_no").fetchall()
            receipts = conn.execute("SELECT count(*) AS n FROM public.pif_receipts").fetchone()["n"]
        with connection(baseline.dsn()) as conn:
            baseline_chunks = conn.execute("SELECT page_no,chunk_no,content_hash FROM documents.chunks WHERE source_id=%s ORDER BY page_no,chunk_no", (original["prepared"]["source_id"],)).fetchall()
        assert candidate_chunks == baseline_chunks and receipts == 9
        inference = next(row["body"] for row in events if row["event"] == "inference_completed")
        embedding = next(row["body"] for row in events if row["event"] == "embedding_completed")
        assert inference["metrics"]["calls"] == inference["metrics"]["validated_outputs"] == 16
        assert inference["metrics"]["gpu_verified"] == embedding["metrics"]["gpu_verified"] == 1
        service = QueryService(registry, Principal("model-proof", frozenset({domain.id}), frozenset({"read"}), state["source_env"]))
        for mode in ["lexical", "semantic", "hybrid"]:
            rows = service.search(domain.id, "pavimento", mode=mode)
            assert rows and all(row["paperless_document_id"] == prepared.paperless_id for row in rows)
        repeated = reconcile(registry, mode="pif")
        assert repeated["pending_pif_runs"] == 0 and sql_counts(domain, prepared.source_id) == after
    output = {"model": state["model"], "model_revision": state["model_revision"], "pif_run_id": run_id,
              "pif_version": __import__("pif").__version__, "first_before": state["first_before"], "before": before,
              "after": after, "activated": True, "identical_144_input_chunks": True, "sql_receipts": receipts,
              "inference": {name: inference[name] for name in ["runtime_version", "metrics"]},
              "embeddings": {name: embedding[name] for name in ["runtime_version", "metrics"]},
              "idempotent": True, "three_search_modes": True, "elapsed_seconds": time.monotonic() - started,
              "baseline_unchanged": sql_counts(baseline, original["prepared"]["source_id"]) == baseline_before,
              "human_semantic_validation": "PENDING", "production_default_changed": False}
    save(directory / "result.private.json", output)
    assert output["baseline_unchanged"]
    print(json.dumps(output), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "local/e2e_real/model-document/error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
