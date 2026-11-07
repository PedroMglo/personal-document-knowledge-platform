"""Complementary SQL/PIF0.5 recovery drill on the existing disposable cluster.

Never stops services, changes source databases or runs restored pipelines. This
is explicitly NOT the coupled cold backup of Paperless volumes and all services.
Only fresh restore_* databases are created; previous drills remain untouched.
"""

import hashlib
import json
import os
import secrets
import subprocess
import sys
import tarfile
from urllib.parse import quote
from uuid import uuid4

import psycopg
from psycopg import sql

from knowledge.adapters import adapter
from knowledge.auth import Principal
from knowledge.backup import encrypt, file_digest, key_bytes, pg_environment, restore_new_databases, unpack
from knowledge.config import Domain, Registry
from knowledge.query import QueryService
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import admin_dsn
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT, configure


def table_fingerprints(database):
    """Hash values locally; never expose SQL rows, OCR or vector values to stdout."""
    result = {}
    with psycopg.connect(admin_dsn(database)) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        tables = conn.execute(
            "SELECT schemaname,tablename FROM pg_tables WHERE schemaname NOT LIKE 'pg_%' "
            "AND schemaname<>'information_schema' ORDER BY schemaname,tablename"
        ).fetchall()
        for schema, table in tables:
            statement = sql.SQL("SELECT to_jsonb(t)::text FROM {}.{} t").format(
                sql.Identifier(schema), sql.Identifier(table)
            )
            hashes = sorted(hashlib.sha256(row[0].encode()).hexdigest() for row in conn.execute(statement))
            result[schema + "." + table] = {
                "rows": len(hashes),
                "sha256": hashlib.sha256("".join(hashes).encode()).hexdigest(),
            }
    return result


def main():
    os.umask(0o077)
    configure()
    suffix = uuid4().hex[:8]
    directory = ROOT / "local/e2e_real" / ("source050-recovery-" + suffix)
    directory.mkdir(mode=0o700)
    save(ROOT / "local/e2e_real/source050-recovery.latest.private.json", {"directory": str(directory)})
    source = directory / "source"
    source.mkdir(mode=0o700)
    states = {
        key: json.loads((ROOT / "local/e2e_real" / key / "state.private.json").read_text())
        for key in ["source050", "source050-real"]
    }
    databases = ["knowledge_control"] + [state["database"] for state in states.values()]
    before = {name: table_fingerprints(name) for name in databases}
    runtime = ROOT / "local/pif-runtime-0.5.0"
    manifest = json.loads((runtime / "release.json").read_text())
    core = "personal_ingestion_framework-0.5.0-py3-none-any.whl"
    assert file_digest(ROOT / "local/pif-releases" / core) == manifest["wheels"][core]

    def official(*arguments, home, control_dsn=None):
        environment = dict(os.environ, PYTHONPATH=str(runtime), PIF_HOME=str(home))
        environment.pop("PIF_CONTROL_DSN", None)
        if control_dsn:
            parameters = psycopg.conninfo.conninfo_to_dict(control_dsn)
            assert parameters["host"] == "127.0.0.1" and parameters["port"] == "55439"
            # The official PIF Store detects PostgreSQL by URI prefix. A libpq
            # key=value string would be interpreted as a SQLite filename.
            environment["PIF_CONTROL_DSN"] = (
                "postgresql://"
                + quote(parameters["user"], safe="")
                + ":"
                + quote(parameters["password"], safe="")
                + "@127.0.0.1:55439/"
                + quote(parameters["dbname"], safe="")
            )
            environment["PIF_MODE"] = "production"
        else:
            environment["PIF_MODE"] = "development"
        result = subprocess.run(
            [sys.executable, "-m", "pif.cli", *arguments],
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120,
        )
        if result.returncode:
            save(
                directory / "official-error.private.json",
                {
                    "operation": arguments[0],
                    "stdout": result.stdout.decode(errors="replace"),
                    "stderr": result.stderr.decode(errors="replace"),
                },
            )
            raise RuntimeError("Official PIF recovery command failed; diagnostics are private")
        return json.loads(result.stdout)

    pif_archive = source / "pif-control.tar.gz"
    official("backup", str(pif_archive), home=ROOT / "local/e2e_real/pif050")
    with tarfile.open(pif_archive) as stream:
        pif_manifest = json.load(stream.extractfile("manifest.json"))
    assert pif_manifest["format"] == "pif-backup/3"
    assert not any(r["state"] in {"queued", "running", "retrying"} for r in pif_manifest["tables"]["runs"])
    for name in databases:
        with (source / (name + ".dump")).open("xb") as output:
            result = subprocess.run(
                ["pg_dump", "--format=custom", "--no-owner", "--no-acl"],
                env=pg_environment(admin_dsn(name)),
                stdout=output,
                stderr=subprocess.PIPE,
                timeout=120,
            )
        if result.returncode:
            raise RuntimeError("Native PostgreSQL dump failed")
    assert before == {name: table_fingerprints(name) for name in databases}, "Source SQL changed during drill"
    save(source / "configuration.private.json", {"states": states, "sql_fingerprints": before})
    integrity = {p.name: file_digest(p) for p in source.iterdir()}
    save(source / "manifest.json", {"version": 1, "files": integrity})
    packed = directory / "snapshot.private.tar"
    with tarfile.open(packed, "w") as stream:
        for member in sorted(source.iterdir()):
            stream.add(member, arcname=member.name, recursive=False)
    key = directory / "key.private"
    key.write_text(secrets.token_hex(32))
    key.chmod(0o600)
    encrypted = directory / "sql-pif-checkpoint.enc"
    encrypt(packed, encrypted, key_bytes(key))
    verified = unpack(encrypted, key, directory / "verified")
    prefix = "restore_s050_" + suffix + "_"
    restored = restore_new_databases(verified, LAB_ADMIN, prefix)
    assert all(table_fingerprints(prefix + name) == before[name] for name in databases)
    pif_database = prefix + "pif_control"
    with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
        assert not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (pif_database,)).fetchone()
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(pif_database)))
        conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(pif_database)))
    target = directory / "pif-restored"
    target_dsn = admin_dsn(pif_database)
    official("migrate", "--confirm-control-db", home=target, control_dsn=target_dsn)
    with psycopg.connect(target_dsn) as conn:
        assert conn.execute("SELECT to_regclass('public.runs') IS NOT NULL").fetchone()[0]
    recovered = official("restore", str(verified / "pif-control.tar.gz"), home=target, control_dsn=target_dsn)
    assert recovered["restored"] and recovered["identities_require_reissue"]
    with psycopg.connect(target_dsn) as conn:
        for table, rows in pif_manifest["tables"].items():
            assert conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))).fetchone()[
                0
            ] == len(rows)
        assert conn.execute("SELECT count(*) FROM catalog WHERE kind='identity'").fetchone()[0] == 0
        run_states = dict(conn.execute("SELECT id,state FROM runs").fetchall())
    linked = 0
    for state in states.values():
        with psycopg.connect(admin_dsn(prefix + state["database"])) as conn:
            active = conn.execute(
                "SELECT activation_run_id FROM documents.sources WHERE state='active'"
            ).fetchall()
            assert active
            assert all(run_states[run_id] == "succeeded" for (run_id,) in active)
            linked += len(active)
    # Fresh readers get SELECT only; restored applications never receive admin DSNs.
    readers = {}
    role_prefix = "restore_s050_" + suffix + "_reader_"
    for index, name in enumerate(databases):
        role, password = role_prefix + str(index), secrets.token_urlsafe(36)
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            conn.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS"
                ).format(sql.Identifier(role), sql.Literal(password))
            )
            conn.execute(
                sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(sql.Identifier(role))
            )
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(prefix + name), sql.Identifier(role)
                )
            )
        with psycopg.connect(admin_dsn(prefix + name)) as conn:
            for (schema,) in conn.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'"
            ):
                conn.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(role)
                    )
                )
                conn.execute(
                    sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(role)
                    )
                )
        parameters = psycopg.conninfo.conninfo_to_dict(admin_dsn(prefix + name))
        parameters.update(user=role, password=password)
        readers[name] = psycopg.conninfo.make_conninfo(**parameters)
    save(directory / "readers.private.json", readers)
    query_results = {}
    for key_name, state in states.items():
        os.environ.update(state["environment"])
        domain = Domain.model_validate(state["domain"])
        domain.database = prefix + domain.database
        domain.dsn_env = "RESTORE_S050_DOMAIN_DSN"
        os.environ[domain.dsn_env] = readers[state["database"]]
        registry = Registry.model_validate(state["registry"]).model_copy(update={"domains": [domain]})
        os.environ[registry.control_dsn_env] = readers["knowledge_control"]
        token_env = state.get("source_env", "PIF050_SOURCE_TOKEN")
        principal = Principal("recovery-reader", frozenset({domain.id}), frozenset({"read"}), token_env)
        service = QueryService(registry, principal)
        word = "pavimento" if key_name.endswith("real") else "telescópio"
        results = {
            mode: len(service.search(domain.id, word, mode=mode))
            for mode in ["lexical", "semantic", "hybrid"]
        }
        assert all(results.values())
        if domain.adapter == "home":
            facts = service.documented_entities(domain.id, limit=100)
        else:
            facts = adapter("generic").documentary_facts(service, domain, "any", 100, 0)
        query_results[key_name] = {"search_counts": results, "facts": len(facts)}
    assert before == {name: table_fingerprints(name) for name in databases}, "Original SQL changed"
    result = {
        "status": "PASS",
        "sql_databases_restored": len(restored),
        "sql_value_hashes_match": True,
        "pif_control_restored_to_postgresql": True,
        "pif_tables": len(pif_manifest["tables"]),
        "frozen_datasets": len(pif_manifest["datasets"]),
        "identities_excluded": True,
        "activated_source_run_links": linked,
        "queries": query_results,
        "original_sql_unchanged": True,
        "restored_pipelines_executed": False,
        "paperless_volumes_included": False,
        "coupled_cold_restore": "BLOCKED_DOCKER_ACCESS",
        "offsite_custody_certified": False,
        "existing_project_postgresql_only": True,
    }
    save(directory / "result.private.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        latest = ROOT / "local/e2e_real/source050-recovery.latest.private.json"
        if latest.exists():
            directory = ROOT / json.loads(latest.read_text())["directory"]
            save(
                directory / "error.private.json",
                {"type": type(exc).__name__, "traceback": traceback.format_exc()},
            )
        # No DSNs, source text, credentials or raw subprocess diagnostics on stdout.
        print(
            json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True
        )
        raise SystemExit(1) from None
