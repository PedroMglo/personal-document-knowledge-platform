"""Restore the PIF control checkpoint paired with the six cloned databases.

Uses only official PIF restore; never runs a restored pipeline or contacts its
original targets. Cross-checks activated SQL sources against restored run IDs.
"""

import argparse
import json
import os
import subprocess
import sys
import tarfile

import psycopg
from pif.backup import TABLES
from pif.service import Service

from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import admin_dsn
from scripts.e2e_private_restore_v2 import DIRECTORY
from scripts.lab_env import configure


def main():
    global DIRECTORY
    parser = argparse.ArgumentParser()
    parser.add_argument("--v3", action="store_true")
    parser.add_argument("--verify-existing", action="store_true", help="Recheck an already restored control without restoring or running pipelines")
    args = parser.parse_args()
    if args.v3:
        DIRECTORY = DIRECTORY.with_name("restore_drill_v3")
    configure()
    os.umask(0o077)
    state = json.loads((DIRECTORY / "state.private.json").read_text())
    archive = DIRECTORY / "verified/pif_control/control.tar.gz"
    target = DIRECTORY / "restored_pif_control"
    if target.exists() and not args.verify_existing:
        raise RuntimeError("Preserve the previous restored control; use a fresh drill")
    if args.verify_existing and not target.is_dir():
        raise RuntimeError("No existing restored control to verify")
    environment = {**os.environ, "PIF_HOME": str(target)}
    environment.pop("PIF_CONTROL_DSN", None)

    def command(*args):
        completed = subprocess.run(
            [sys.executable, "-m", "pif.cli", *args],
            env=environment,
            capture_output=True,
            timeout=120,
        )
        if completed.returncode:
            save(
                DIRECTORY / "pif_operator_error.private.json",
                {
                    "command": args[0],
                    "returncode": completed.returncode,
                    "stdout": completed.stdout.decode(errors="replace"),
                    "stderr": completed.stderr.decode(errors="replace"),
                },
            )
            raise RuntimeError("Official restore failed; diagnostics remain private")
        return json.loads(completed.stdout)

    if not args.verify_existing:
        command("migrate", "--confirm-control-db")
        restored = command("restore", str(archive))
        assert restored["restored"] and restored["identities_require_reissue"]
    with tarfile.open(archive, "r:gz") as stream:
        manifest = json.load(stream.extractfile("manifest.json"))
    service = Service(target)
    with service.store.tx() as tx:
        counts = {name: tx.execute("SELECT count(*) AS n FROM " + name).fetchone()["n"] for name in TABLES}
        assert all(counts[name] == len(manifest["tables"][name]) for name in TABLES)
        assert tx.execute("SELECT count(*) AS n FROM catalog WHERE kind='identity'").fetchone()["n"] == 0
        runs = {row["id"]: row["state"] for row in tx.execute("SELECT id,state FROM runs").fetchall()}
    checked = 0
    for database, tables in state["before_sql"].items():
        if "documents.sources" not in tables:
            continue
        with psycopg.connect(admin_dsn(state["restored_databases"][database])) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            rows = conn.execute(
                "SELECT activation_run_id FROM documents.sources "
                "WHERE state='active' AND activation_run_id IS NOT NULL"
            ).fetchall()
            for (run_id,) in rows:
                assert run_id in runs and runs[run_id] == "succeeded"
                checked += 1
    assert checked >= 2
    result = json.loads((DIRECTORY / "result.private.json").read_text())
    result.update(
        pif_control_tables_match=counts,
        pif_identities_require_reissue=True,
        pif_activation_run_crosslinks_checked=checked,
        restored_pif_pipelines_executed=False,
    )
    save(DIRECTORY / "result.private.json", result)
    print(json.dumps({"pif_control_restored": True, "tables_match": counts, "activated_source_links": checked}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            DIRECTORY / "pif_checkpoint_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1)
