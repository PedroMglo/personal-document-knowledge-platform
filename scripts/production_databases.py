"""Apply the owner's bounded four-database plan on the EXISTING 5432 cluster.

Creates only new approved objects. No DROP, password rotation, document writes,
service/network changes, PIF deployment or inference. Credentials/journal are
private and saved before DDL; object comments bind resumable work to its journal.
"""

import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from knowledge.adapters import adapter
from knowledge.config import Registry
from knowledge.db import migrate
from knowledge.sync import register_domains
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT

DIRECTORY = ROOT / "local/production"
STATE = DIRECTORY / "database-application.private.json"
DATABASE_OWNERS = {
    "paperless": "paperless_app", "knowledge_control": "pdkp_control_migrator",
    "home_knowledge": "pdkp_home_migrator", "personal_knowledge": "pdkp_personal_migrator",
}
ROLES = ["paperless_app", "pdkp_control_migrator", "pdkp_control_runtime",
         "pdkp_home_migrator", "pdkp_home_runtime", "pdkp_home_pif_writer",
         "pdkp_personal_migrator", "pdkp_personal_runtime", "pdkp_personal_pif_writer"]


def admin(body, database="postgres"):
    if database not in {"postgres", *DATABASE_OWNERS}:
        raise ValueError("Database outside the approved production scope")
    result = subprocess.run([
        "docker", "exec", "-i", "-u", "postgres", "pmglo-postgresql", "sh", "-c",
        'exec psql -U "$POSTGRES_USER" -d "$1" -XAt -v ON_ERROR_STOP=1',
        "pdkp-psql", database,
    ], input=(body.as_string() if isinstance(body, sql.Composable) else body).encode(),
        capture_output=True, timeout=90)
    if result.returncode:
        save(DIRECTORY / "database-error.private.json", {
            "stdout": result.stdout.decode(errors="replace"),
            "stderr": result.stderr.decode(errors="replace"), "database": database,
        })
        raise RuntimeError("Bounded SQL operation failed; details are private")
    return result.stdout.decode().strip()


def main():
    import hashlib

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument("--stage", choices=["create", "migrate", "all"], default="all")
    args = parser.parse_args()
    os.umask(0o077)
    plan = json.loads(args.plan.read_text())
    assert set(plan["databases"]) == set(DATABASE_OWNERS) and set(plan["roles"]) == set(ROLES)
    assert plan["executes_sql"] is False
    for name, digest in plan["files"].items():
        assert hashlib.sha256((args.plan.parent / name).read_bytes()).hexdigest() == digest
    if STATE.exists():
        state = json.loads(STATE.read_text())
        assert state["plan_sha256"] == hashlib.sha256(args.plan.read_bytes()).hexdigest()
        if state.get("status") == "DATABASES_MIGRATED" and state.get("paperless_data_restored"):
            print(json.dumps({"status": "ALREADY_APPLIED", "production_data_changed": False}))
            return
    else:
        assert args.stage != "migrate", "Create approved objects and prepare mTLS first"
        # Must be completely conflict-free before saving the first DDL intent.
        for relation, column, names in [("pg_roles", "rolname", ROLES),
                                         ("pg_database", "datname", list(DATABASE_OWNERS))]:
            count = admin(sql.SQL("SELECT count(*) FROM {} WHERE {} IN ({})").format(
                sql.Identifier(relation), sql.Identifier(column),
                sql.SQL(",").join(map(sql.Literal, names))))
            assert count == "0", "An approved name already exists; refuse takeover"
        state = {
            "operation": "pdkp-" + uuid4().hex, "plan_sha256": hashlib.sha256(args.plan.read_bytes()).hexdigest(),
            "authorization": "Owner approved the bounded plan in this session, 2026-11-02",
            "passwords": {role: secrets.token_urlsafe(48) for role in ROLES},
            "roles": [], "databases": [], "status": "PREPARED",
        }
        save(STATE, state)
    marker = state["operation"]
    for role in ROLES:
        existing = admin(sql.SQL("SELECT coalesce(shobj_description(oid,'pg_authid'),'') FROM pg_roles WHERE rolname={}").format(sql.Literal(role)))
        if existing:
            assert existing == marker, "Refuse an existing role with a different owner journal"
        else:
            # An uncommented pre-existing role must never be adopted.
            assert admin(sql.SQL("SELECT count(*) FROM pg_roles WHERE rolname={}").format(sql.Literal(role))) == "0"
            admin(sql.SQL("BEGIN; CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS; COMMENT ON ROLE {} IS {}; COMMIT;").format(
                sql.Identifier(role), sql.Literal(state["passwords"][role]), sql.Identifier(role), sql.Literal(marker)))
        if role not in state["roles"]:
            state["roles"].append(role)
            save(STATE, state)
    for database, owner in DATABASE_OWNERS.items():
        existing = admin(sql.SQL("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname={}").format(sql.Literal(database)))
        if existing:
            assert existing == owner and owner in state["roles"], "Refuse a database outside this journal"
        else:
            admin(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database), sql.Identifier(owner)))
        admin(sql.SQL("COMMENT ON DATABASE {} IS {}; REVOKE ALL ON DATABASE {} FROM PUBLIC;").format(
            sql.Identifier(database), sql.Literal(marker), sql.Identifier(database)))
        allowed = [owner]
        if database != "paperless":
            allowed.append(owner.removesuffix("_migrator") + "_runtime")
            if database != "knowledge_control":
                allowed.append(owner.removesuffix("_migrator") + "_pif_writer")
        admin(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
            sql.Identifier(database), sql.SQL(",").join(map(sql.Identifier, allowed))))
        admin("REVOKE CREATE ON SCHEMA public FROM PUBLIC;", database)
        if database in {"home_knowledge", "personal_knowledge"}:
            admin("CREATE EXTENSION IF NOT EXISTS vector; CREATE EXTENSION IF NOT EXISTS pgcrypto;", database)
        if database not in state["databases"]:
            state["databases"].append(database)
            save(STATE, state)
    if args.stage == "create":
        state["status"] = "DATABASES_CREATED"
        save(STATE, state)
        print(json.dumps({"status": "DATABASES_CREATED", "databases": len(state["databases"]),
                          "roles": len(state["roles"]), "next": "prepare role-specific mTLS identities"}))
        return
    registry = Registry.load(args.plan.parent / "domains.yaml")

    def dsn(role, database):
        tls = DIRECTORY / "tls" / role
        if not all((tls / name).is_file() for name in ["ca.crt", "tls.crt", "tls.key"]):
            raise ValueError("Prepare each new role's own mTLS identity before network access")
        return make_conninfo(host="postgres.localhost", hostaddr="127.0.0.1", port="5432", dbname=database,
                             user=role, password=state["passwords"][role], sslmode="verify-full",
                             sslrootcert=str(tls / "ca.crt"), sslcert=str(tls / "tls.crt"),
                             sslkey=str(tls / "tls.key"))

    environment = {
        "CONTROL_MIGRATION_URL": dsn("pdkp_control_migrator", "knowledge_control"),
        registry.control_dsn_env: dsn("pdkp_control_runtime", "knowledge_control"),
    }
    for domain in registry.domains:
        environment[domain.migration_dsn_env] = dsn("pdkp_" + domain.id + "_migrator", domain.database)
        environment[domain.dsn_env] = dsn("pdkp_" + domain.id + "_runtime", domain.database)
    state["environment"] = environment
    save(STATE, state)
    os.environ.update(environment)
    migrate(environment["CONTROL_MIGRATION_URL"], registry.control_database,
            sorted((ROOT / "db/control").glob("*.sql")))
    for domain in registry.domains:
        migrate(environment[domain.migration_dsn_env], domain.database,
                adapter(domain.adapter).migrations(), namespace=domain.adapter)
    # Apply only reviewed grants. Meta-commands switch only among the four new databases.
    for name in ["grants.sql", "pif-grants.sql"]:
        admin((args.plan.parent / name).read_text())
    register_domains(registry)
    counts = {}
    for domain in registry.domains:
        with psycopg.connect(environment[domain.dsn_env], connect_timeout=5) as conn:
            assert conn.execute("SELECT current_database()").fetchone()[0] == domain.database
            counts[domain.id] = {
                "sources": conn.execute("SELECT count(*) FROM documents.sources").fetchone()[0],
                "chunks": conn.execute("SELECT count(*) FROM documents.chunks").fetchone()[0],
                "vectors": conn.execute("SELECT count(*) FROM search.chunk_embeddings").fetchone()[0],
            }
            assert all(value == 0 for value in counts[domain.id].values()), "New domain unexpectedly contains data"
            assert conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
    state.update(status="DATABASES_MIGRATED", knowledge_counts=counts,
                 paperless_data_restored=False, pif_control_created=False)
    save(STATE, state)
    print(json.dumps({"status": state["status"], "new_databases": len(state["databases"]),
                      "new_roles": len(state["roles"]), "empty_knowledge_domains": len(counts),
                      "pgvector": "PASS", "paperless_cutover": "PENDING", "new_server_created": False}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "database-application-error.private.json", {
            "type": type(exc).__name__, "traceback": traceback.format_exc(),
        })
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
