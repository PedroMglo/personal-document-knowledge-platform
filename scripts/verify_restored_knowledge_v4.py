"""Read-only REST/MCP/local-RAG verification of the existing v4 restored data.

Creates three reader roles only on the disposable 55439 cluster. No new server,
restore over data, source writes or execution of restored PIF controls/pipelines.
"""

import json
import os
import secrets
import sys
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge.config import Domain, Registry
from scripts import e2e_source050_deferred as qa
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import admin_dsn
from scripts.e2e_source050_restore import table_fingerprints
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT

DIRECTORY = ROOT / "local/e2e_real/restore_drill_v4/knowledge-query-check"


def main():
    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    state_file = DIRECTORY / "state.private.json"
    restore = json.loads((DIRECTORY.parent / "state.private.json").read_text())
    states = {key: json.loads((DIRECTORY.parent / "verified/configuration" / filename).read_text())
              for key, filename in restore["source050_states"].items()}
    databases = {"control": restore["restored_databases"]["knowledge_control"],
                 **{key: restore["restored_databases"][value["database"]] for key, value in states.items()}}
    if state_file.exists():
        state = json.loads(state_file.read_text())
    else:
        suffix = uuid4().hex[:8]
        state = {"roles": {key: "restore_v4_reader_" + suffix + "_" + str(index) for index, key in enumerate(databases)},
                 "passwords": {key: secrets.token_urlsafe(40) for key in databases}, "created": []}
        save(state_file, state)
    params = conninfo_to_dict(LAB_ADMIN)
    assert params["host"] == "127.0.0.1" and params["port"] == "55439"
    before = {key: table_fingerprints(name) for key, name in databases.items()}
    for key, database in databases.items():
        role = state["roles"][key]
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
            if not exists:
                conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(sql.Identifier(role), sql.Literal(state["passwords"][key])))
                state["created"].append(role)
                save(state_file, state)
            else:
                assert role in state["created"], "Refuse to adopt another session's role"
            conn.execute(sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(sql.Identifier(role)))
            conn.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(database), sql.Identifier(role)))
        with psycopg.connect(admin_dsn(database)) as conn:
            schemas = conn.execute("SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'").fetchall()
            for (schema,) in schemas:
                conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(role)))
                conn.execute(sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(sql.Identifier(schema), sql.Identifier(role)))
    dsns = {key: make_conninfo(host="127.0.0.1", port="55439", dbname=name,
        user=state["roles"][key], password=state["passwords"][key]) for key, name in databases.items()}
    qa.DIRECTORY = DIRECTORY
    results = {}
    for key, original in states.items():
        domain = Domain.model_validate({**original["domain"], "database": databases[key],
            "dsn_env": "RESTORED_DOMAIN_DSN", "migration_dsn_env": "UNUSED_RESTORE_MIGRATOR"})
        registry = Registry.model_validate({**original["registry"], "domains": [domain.model_dump()],
            "control_database": databases["control"], "control_dsn_env": "RESTORED_CONTROL_DSN"})
        os.environ.update(RESTORED_CONTROL_DSN=dsns["control"], RESTORED_DOMAIN_DSN=dsns[key])
        token_env = original.get("source_env", "PIF050_SOURCE_TOKEN")
        client = {"source_token": original["environment"][token_env],
            "documents": {"D1": next(iter(original["documents"].values()))}, "verify_semantic": True,
            "client_query": "pavimento" if domain.adapter == "home" else "telescópio",
            "client_question": "Que isolamento está documentado?" if domain.adapter == "home" else "Qual é a referência documentada do telescópio?"}
        results[key] = qa.check_clients(client, registry, domain, "restored-" + key, partial=False)
    assert before == {key: table_fingerprints(name) for key, name in databases.items()}
    report = {"status": "PASS", "restored_domains": len(results), "clients": results,
              "all_restored_table_value_hashes_unchanged": True, "reader_roles": 3,
              "pif_controls_executed": False, "production_changed": False}
    save(DIRECTORY / "result.json", report)
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        sys.exit(1)
