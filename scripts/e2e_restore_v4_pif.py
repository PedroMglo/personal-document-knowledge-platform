"""Recover both cold-checkpoint PIF controls into fresh PostgreSQL databases.

Uses only the frozen official CLIs for migrate/restore. Never executes restored
pipelines or contacts their targets. Source databases and PIF homes are untouched.
"""

import hashlib
import json
import os
import subprocess
import sys
import tarfile
from urllib.parse import quote

import psycopg
from psycopg import sql

from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import admin_dsn
from scripts.e2e_private_restore_v4 import DIRECTORY, PREFIX, STATE
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT


def uri(dsn):
    values = psycopg.conninfo.conninfo_to_dict(dsn)
    assert values["host"] == "127.0.0.1" and values["port"] == "55439"
    return (
        "postgresql://"
        + quote(values["user"], safe="")
        + ":"
        + quote(values["password"], safe="")
        + "@127.0.0.1:55439/"
        + quote(values["dbname"], safe="")
    )


def main():
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    assert state["cold_checkpoint_complete"] and state["sql_restore_verified"]
    runs, reports = {}, {}
    journal_path = DIRECTORY / "pif-restore-journal.private.json"
    journal = json.loads(journal_path.read_text()) if journal_path.exists() else {}
    for version, suffix in [("0.4.1", "pif041"), ("0.5.0", "pif050")]:
        archive = DIRECTORY / "verified/pif_control" / ("control-" + version + ".tar.gz")
        with tarfile.open(archive) as stream:
            manifest = json.load(stream.extractfile("manifest.json"))
        database = PREFIX + suffix
        if version not in journal:
            with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
                if conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone():
                    raise RuntimeError("Refuse an existing PIF restore destination")
            journal[version] = {
                "database": database,
                "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
            }
            save(journal_path, journal)
        assert journal[version]["database"] == database
        assert journal[version]["archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone():
                conn.execute(
                    sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database))
                )
                conn.execute(
                    sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database))
                )
        home = DIRECTORY / ("restored-pif-" + version)
        environment = dict(
            os.environ,
            PYTHONPATH=str(ROOT / ("local/pif-runtime-" + version)),
            PIF_HOME=str(home),
            PIF_CONTROL_DSN=uri(admin_dsn(database)),
            PIF_MODE="production",
        )

        def official(*arguments):
            result = subprocess.run(
                [sys.executable, "-m", "pif.cli", *arguments],
                env=environment,
                capture_output=True,
                timeout=120,
            )
            if result.returncode:
                save(
                    DIRECTORY / ("pif-restore-" + version + "-error.private.json"),
                    {
                        "operation": arguments[0],
                        "stdout": result.stdout.decode(errors="replace"),
                        "stderr": result.stderr.decode(errors="replace"),
                    },
                )
                raise RuntimeError("Official PIF recovery command failed")
            return json.loads(result.stdout)

        official("migrate", "--confirm-control-db")
        if not journal[version].get("restored"):
            with psycopg.connect(admin_dsn(database)) as conn:
                current_runs = conn.execute("SELECT count(*) FROM runs").fetchone()[0]
            if not current_runs:
                result = official("restore", str(archive))
                assert result["restored"] and result["identities_require_reissue"]
        with psycopg.connect(admin_dsn(database)) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            counts = {}
            for table, rows in manifest["tables"].items():
                counts[table] = conn.execute(
                    sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(table))
                ).fetchone()[0]
                assert counts[table] == len(rows)
            assert conn.execute("SELECT count(*) FROM catalog WHERE kind='identity'").fetchone()[0] == 0
            for run_id, status in conn.execute("SELECT id,state FROM runs"):
                assert run_id not in runs or runs[run_id] == status
                runs[run_id] = status
        dataset_count = 0
        for digest in manifest.get("datasets", {}):
            matching = [
                p
                for p in (home / "datasets").rglob("*.json")
                if hashlib.sha256(p.read_bytes()).hexdigest() == digest
            ]
            assert len(matching) == 1
            dataset_count += 1
        journal[version]["restored"] = True
        save(journal_path, journal)
        reports[version] = {
            "backend": "postgresql",
            "tables": len(counts),
            "datasets": dataset_count,
            "identities_excluded": True,
            "rows_match": True,
        }
    linked = 0
    for database, tables in state["before_sql"].items():
        if "documents.sources" not in tables:
            continue
        with psycopg.connect(admin_dsn(state["restored_databases"][database])) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            for (run_id,) in conn.execute(
                "SELECT activation_run_id FROM documents.sources WHERE state='active' AND activation_run_id IS NOT NULL"
            ):
                assert runs.get(run_id) == "succeeded"
                linked += 1
    assert linked >= 8
    result = {
        "status": "PASS",
        "controls": reports,
        "activated_source_links": linked,
        "restored_pipelines_executed": False,
        "existing_project_postgresql_only": True,
    }
    save(DIRECTORY / "pif-restore.private.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            DIRECTORY / "pif-restore-error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
