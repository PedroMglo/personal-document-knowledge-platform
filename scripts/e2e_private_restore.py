"""Phased cold-restore drill on the EXISTING project PostgreSQL server only.

Container stop/copy/native PG18 dump/restore operations are separate explicit
operator steps. No Docker socket or second PostgreSQL server is used here.
"""

import argparse
import hashlib
import json
import os
import secrets
import shutil

import httpx
import psycopg
from psycopg import sql

from knowledge.backup import snapshot, unpack
from scripts.e2e_pif_prepare import save
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/restore_drill"
STATE = DIRECTORY / "state.private.json"
PREFIX = "restore_20261101_"


def admin_dsn(name):
    parameters = psycopg.conninfo.conninfo_to_dict(LAB_ADMIN)
    assert parameters["host"] == "127.0.0.1" and parameters["port"] == "55439"
    parameters["dbname"] = name
    return psycopg.conninfo.make_conninfo(**parameters)


def counts(database):
    with psycopg.connect(admin_dsn(database)) as conn:
        tables = conn.execute(
            "SELECT schemaname,tablename FROM pg_tables WHERE schemaname NOT LIKE 'pg_%' AND schemaname<>'information_schema' ORDER BY schemaname,tablename"
        ).fetchall()
        return {
            f"{schema}.{table}": conn.execute(
                sql.SQL("SELECT count(*) FROM {}.{}").format(sql.Identifier(schema), sql.Identifier(table))
            ).fetchone()[0]
            for schema, table in tables
        }


def baseline():
    if STATE.exists():
        raise RuntimeError("Restore drill already initialized; preserve its evidence")
    DIRECTORY.mkdir(mode=0o700, exist_ok=False)
    source = DIRECTORY / "source"
    source.mkdir(mode=0o700)
    for name in [
        "paperless_media",
        "paperless_data",
        "paperless_consume",
        "paperless_export",
        "database_exports",
        "configuration",
    ]:
        (source / name).mkdir(mode=0o700)
    private = json.loads((ROOT / "local/e2e_real/pif_real.private.json").read_text())
    names = ["paperless", "knowledge_control", "home_knowledge", "sample_knowledge", private["database"]]
    state = {
        "original_databases": names,
        "restored_databases": {name: PREFIX + name for name in names},
        "before_sql": {name: counts(name) for name in names},
    }
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    imported = json.loads((ROOT / "local/e2e_real/paperless_import.private.json").read_text())
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=180,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        response = client.get("/api/documents/")
        response.raise_for_status()
        state["paperless_document_count"] = response.json()["count"]
        state["original_hashes"] = {}
        for label, item in imported.items():
            response = client.get(f"/api/documents/{item['paperless_id']}/download/?original=true")
            response.raise_for_status()
            digest = hashlib.sha256(response.content).hexdigest()
            assert digest == item["sha256"]
            state["original_hashes"][label] = {"id": item["paperless_id"], "sha256": digest}
    configuration = source / "configuration"
    for name in [
        "lab.database.private.json",
        "lab.private.env",
        "domains.lab.yaml",
        "identities.lab.json",
        "credentials.lab.json",
        "paperless.lab.json",
    ]:
        shutil.copy2(ROOT / "local" / name, configuration / name)
    for name in ["pif_real.private.json", "pif_real_run.private.json"]:
        shutil.copy2(ROOT / "local/e2e_real" / name, configuration / name)
    state["app_role"] = "restore_20261101_paperless_app"
    state["app_password"] = secrets.token_urlsafe(40)
    key = DIRECTORY / "key.private"
    key.write_text(secrets.token_hex(32))
    key.chmod(0o600)
    save(STATE, state)
    print(
        json.dumps(
            {"stage": "baseline", "databases": names, "private_originals": len(state["original_hashes"])}
        )
    )


def encrypt_snapshot(state):
    source = DIRECTORY / "source"
    for name in state["original_databases"]:
        dump = source / "database_exports" / (name + ".dump")
        assert dump.read_bytes()[:5] == b"PGDMP"
        dump.chmod(0o600)
    archive = snapshot(
        DIRECTORY / "encrypted",
        DIRECTORY / "key.private",
        {},
        {p.name: p for p in source.iterdir()},
        quiesced=True,
    )
    verified = unpack(archive, DIRECTORY / "key.private", DIRECTORY / "verified")
    state.update(archive=archive.name, verified=True)
    save(STATE, state)
    print(
        json.dumps(
            {
                "stage": "encrypted_verified",
                "database_dumps": len(state["original_databases"]),
                "files_verified": len(list(verified.rglob("*"))),
            }
        )
    )


def create_databases(state):
    with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
        names = list(state["restored_databases"].values())
        assert all(name.startswith(PREFIX) for name in names)
        if conn.execute("SELECT 1 FROM pg_database WHERE datname=ANY(%s)", (names,)).fetchone():
            raise RuntimeError("Restore requires entirely new databases")
        conn.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(state["app_role"]), sql.Literal(state["app_password"])
            )
        )
        for name in names:
            conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
    state["created_new_databases"] = True
    save(STATE, state)
    print(json.dumps({"stage": "created_new_databases", "existing_server_only": True, "names": names}))


def configure_restored(state):
    restored = state["restored_databases"]["paperless"]
    with psycopg.connect(admin_dsn(restored)) as conn:
        role = sql.Identifier(state["app_role"])
        conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(sql.Identifier(restored), role))
        conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(role))
        for (name,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall():
            conn.execute(sql.SQL("ALTER TABLE public.{} OWNER TO {}").format(sql.Identifier(name), role))
        for (name,) in conn.execute(
            "SELECT sequencename FROM pg_sequences WHERE schemaname='public'"
        ).fetchall():
            conn.execute(sql.SQL("ALTER SEQUENCE public.{} OWNER TO {}").format(sql.Identifier(name), role))
    private_env = dict(
        line.split("=", 1)
        for line in (ROOT / "local/lab.private.env").read_text().splitlines()
        if "=" in line
    )
    environment = {
        "PAPERLESS_DBHOST": "postgres",
        "PAPERLESS_DBPORT": "5432",
        "PAPERLESS_DBNAME": restored,
        "PAPERLESS_DBUSER": state["app_role"],
        "PAPERLESS_DBPASS": state["app_password"],
        "PAPERLESS_SECRET_KEY": private_env["PDKP_LAB_SECRET_KEY"],
        "PAPERLESS_REDIS": "redis://pdkp-restore-broker:6379",
        "PAPERLESS_URL": "http://localhost:18090",
        "PAPERLESS_OCR_LANGUAGE": "por+eng",
        "PAPERLESS_OCR_LANGUAGES": "por",
        "PAPERLESS_TASK_WORKERS": "1",
        "PAPERLESS_THREADS_PER_WORKER": "2",
        "PAPERLESS_WEBSERVER_WORKERS": "1",
        "PAPERLESS_CONSUMER_DELETE_DUPLICATES": "true",
        "PAPERLESS_TIME_ZONE": "Europe/Lisbon",
    }
    path = DIRECTORY / "paperless.runtime.private.env"
    path.write_text("\n".join(f"{key}={value}" for key, value in environment.items()) + "\n")
    path.chmod(0o600)
    print(json.dumps({"stage": "restored_application_configured", "password_preserved": True}))


def verify(state):
    assert state.get("sql_restore_verified") is True
    tokens = json.loads((DIRECTORY / "verified/configuration/paperless.lab.json").read_text())
    with httpx.Client(
        base_url="http://127.0.0.1:18090",
        trust_env=False,
        timeout=180,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        response = client.get("/api/documents/")
        response.raise_for_status()
        assert response.json()["count"] == state["paperless_document_count"]
        for item in state["original_hashes"].values():
            response = client.get(f"/api/documents/{item['id']}/download/?original=true")
            response.raise_for_status()
            assert hashlib.sha256(response.content).hexdigest() == item["sha256"]
            response = client.get(f"/api/documents/{item['id']}/")
            response.raise_for_status()
            assert len(response.json()["content"]) > 1000
    result = {
        "existing_postgresql_server_only": True,
        "databases_restored": len(state["restored_databases"]),
        "sql_table_counts_match": True,
        "paperless_document_count_matches": True,
        "private_original_hashes_match": True,
        "ocr_text_restored": True,
        "archive_encrypted_and_verified": True,
        "knowledge_queries": "pending_read_only_verification",
        "offsite": "not_configured",
    }
    save(DIRECTORY / "result.private.json", result)
    print(json.dumps(result))


def main():
    os.umask(0o077)
    configure()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "stage",
        choices=["baseline", "freeze-counts", "encrypt", "create", "configure", "sql-verify", "verify"],
    )
    stage = parser.parse_args().stage
    if stage == "baseline":
        baseline()
        return
    state = json.loads(STATE.read_text())
    if stage == "freeze-counts":
        state["before_sql"] = {name: counts(name) for name in state["original_databases"]}
        state["writers_stopped_baseline"] = True
        save(STATE, state)
        print(json.dumps({"stage": "frozen_sql_baseline", "databases": len(state["before_sql"])}))
        return
    if stage == "sql-verify":
        after = {original: counts(restored) for original, restored in state["restored_databases"].items()}
        assert after == state["before_sql"]
        state["sql_restore_verified"] = True
        save(STATE, state)
        print(json.dumps({"stage": "sql_restore_verified", "databases": len(after)}))
        return
    {
        "encrypt": encrypt_snapshot,
        "create": create_databases,
        "configure": configure_restored,
        "verify": verify,
    }[stage](state)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/restore_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "restore_error.private.json",
                }
            )
        )
        raise SystemExit(1)
