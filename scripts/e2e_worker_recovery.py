"""Kill an official PIF worker after a committed target, then recover its lease.

Synthetic data only; fresh control/target database on the existing QA cluster.
Uses the published Worker.after_target fault hook, without changing PIF code.
No AI is invoked or claimed by this transport/recovery test.
"""

import argparse
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from urllib.parse import quote
from uuid import uuid4

import psycopg
from psycopg import sql

from scripts.e2e_pif_prepare import save
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/worker-recovery"


def main():
    from pif.engine import Worker
    from pif.service import Service

    parser = argparse.ArgumentParser()
    parser.add_argument("--crash-child", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    if args.crash_child:
        def crash(index, run, receipt):
            if index == 1:
                os.kill(os.getpid(), signal.SIGKILL)

        Worker(Service().engine, after_target=crash, lease=3).once()
        raise RuntimeError("Crash hook was not reached")

    configure()
    DIRECTORY.mkdir(mode=0o700, exist_ok=False)
    params = psycopg.conninfo.conninfo_to_dict(LAB_ADMIN)
    assert params["host"] == "127.0.0.1" and params["port"] == "55439"
    database = "e2e_worker_" + uuid4().hex[:8]
    roles = {kind: database + "_" + kind for kind in ["owner", "writer"]}
    passwords = {kind: secrets.token_urlsafe(36) for kind in roles}
    # PIF Store selects its backend from the URI scheme, not libpq keyword DSNs.
    dsns = {kind: f"postgresql://{quote(roles[kind], safe='')}:{quote(passwords[kind], safe='')}@127.0.0.1:55439/{database}"
            for kind in roles}
    save(DIRECTORY / "state.private.json", {"database": database, "roles": roles, "dsns": dsns})
    with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
        for kind, role in roles.items():
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(
                sql.Identifier(role), sql.Literal(passwords[kind])))
        conn.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database), sql.Identifier(roles["owner"])))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
        conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), sql.Identifier(roles["writer"])))
    with psycopg.connect(dsns["owner"]) as conn:
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        conn.execute("CREATE SCHEMA recovery")
        for name in ["first", "second"]:
            conn.execute(sql.SQL("CREATE TABLE recovery.{} (pif_project text NOT NULL,pif_pipeline text NOT NULL,pif_target text NOT NULL,id text NOT NULL,body text NOT NULL,PRIMARY KEY(pif_project,pif_pipeline,pif_target,id))").format(sql.Identifier(name)))
        conn.execute("CREATE TABLE public.pif_receipts(namespace text PRIMARY KEY,generation double precision NOT NULL,delivery_id text NOT NULL)")
        writer = sql.Identifier(roles["writer"])
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA public,recovery TO {}").format(writer))
        conn.execute(sql.SQL("GRANT SELECT,INSERT,DELETE ON recovery.first,recovery.second TO {}").format(writer))
        conn.execute(sql.SQL("GRANT SELECT,INSERT,UPDATE ON public.pif_receipts TO {}").format(writer))

    home = DIRECTORY / "pif"
    service = Service(home=home, location=dsns["owner"])
    assert service.initialize()["backend"] == "postgresql"
    project = "knowledge_worker_recovery"
    service.store.put("project", project, project, {"project_id": project}, immutable=True)
    source = home / "synthetic.json"
    save(source, [{"id": "fixture-1", "text": "  synthetic recovery one  "},
                  {"id": "fixture-2", "text": "  synthetic recovery two  "}])
    connections = [
        {"ref": "ref:recovery_source", "driver": "file", "active": True,
         "config": {"path": str(source), "format": "json", "scope": "synthetic"}},
        {"ref": "ref:recovery_sink", "driver": "postgres", "active": True,
         "secret_ref": "env:PDKP_RECOVERY_SINK_DSN", "config": {"mode": "write", "datasets": {
             name: {"schema": "recovery", "table": name, "columns": ["id", "body"]}
             for name in ["first", "second"]}}},
    ]
    for connection in connections:
        connection.update(api_version="pif/connection/v1", kind="connection")
        service.store.put("connection", connection["ref"], project, connection, immutable=True)
    pipeline = {
        "api_version": "pif/pipeline/v2", "kind": "pipeline", "project_id": project,
        "pipeline_id": "crash-recovery", "revision": 1,
        "source": {"type": "file", "connection_ref": "ref:recovery_source"},
        "policy": {"default": "deny", "classification_scopes": ["synthetic"], "source_selectors": {"all": True}},
        "processors": [{"use": "core.normalize@1.0.0", "with": {"fields": ["text"]}}],
        "targets": [{"id": name, "connection_ref": "ref:recovery_sink", "dataset_ref": name,
                     "mode": "upsert", "mapping": {"id": "id", "body": "text"}}
                    for name in ["first", "second"]],
    }
    service.engine.register(pipeline, project, "local-operator")
    request = {"api_version": "pif/run/v1", "project_id": project,
               "pipeline_ref": "crash-recovery@1", "idempotency_key": uuid4().hex,
               "source_input": {}, "ttl_seconds": 600}
    run = service.engine.submit(request, project, "local-operator")
    environment = {key: os.environ[key] for key in ["PATH", "PYTHONPATH", "LANG", "LC_ALL"] if key in os.environ}
    environment.update(PIF_HOME=str(home), PIF_CONTROL_DSN=dsns["owner"], PIF_MODE="development",
                       PDKP_RECOVERY_SINK_DSN=dsns["writer"])

    def counts():
        with psycopg.connect(dsns["owner"]) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            return {name: conn.execute(sql.SQL("SELECT count(*) FROM {}").format(
                sql.Identifier("public", "pif_receipts") if name == "pif_receipts" else sql.Identifier("recovery", name))).fetchone()[0]
                    for name in ["first", "second", "pif_receipts"]}

    def child(command, filename):
        with (DIRECTORY / filename).open("wb") as log:
            return subprocess.run([sys.executable, "-m", *command], env=environment,
                                  stdout=log, stderr=log, timeout=120)

    assert counts() == {"first": 0, "second": 0, "pif_receipts": 0}
    crashed = child(["scripts.e2e_worker_recovery", "--crash-child"], "crashed.private.log")
    assert crashed.returncode == -signal.SIGKILL
    partial = counts()
    assert partial == {"first": 2, "second": 0, "pif_receipts": 1}
    status = service.store.run(project, run["id"])
    assert status["state"] == "running" and status["attempt"] == 1
    # Let the real lease expire; do not alter queue timestamps or target receipts.
    time.sleep(4)
    recovered = child(["pif.cli", "worker", "--once"], "recovered.private.log")
    assert recovered.returncode == 0
    status = service.store.run(project, run["id"])
    assert status["state"] == "succeeded" and status["attempt"] == 2
    after = counts()
    assert after == {"first": 2, "second": 2, "pif_receipts": 2}
    again = service.engine.submit(request, project, "local-operator")
    assert again["id"] == run["id"] and counts() == after
    with psycopg.connect(dsns["owner"]) as conn:
        for name in ["first", "second"]:
            rows = conn.execute(sql.SQL("SELECT body FROM recovery.{} ORDER BY id").format(sql.Identifier(name))).fetchall()
            assert rows == [("synthetic recovery one",), ("synthetic recovery two",)]
    result = {"status": "PASS", "pif_version": __import__("pif").__version__, "run_id": run["id"],
              "control_backend": "postgresql", "existing_qa_server_only": True, "synthetic_only": True,
              "ai_invoked": False, "sigkill_after_first_target_commit": True,
              "before": {"first": 0, "second": 0, "pif_receipts": 0}, "partial": partial,
              "after": after, "recovered_attempt": status["attempt"], "idempotent_resubmit": True,
              "cross_target_atomicity_claimed": False}
    save(DIRECTORY / "result.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        DIRECTORY.mkdir(mode=0o700, exist_ok=True)
        save(DIRECTORY / "error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
