"""Current coupled cold checkpoint, including PIF0.4/0.5 and Paperless volumes.

Only the named pdkp project writers are temporarily stopped. PostgreSQL, inference
and unrelated workloads remain running. A durable journal and finally block
restart precisely the services originally running. Restores use fresh databases.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import httpx

from knowledge.backup import copy_offsite, pg_environment
from scripts import e2e_private_restore_v3 as previous
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import admin_dsn
from scripts.e2e_source050_restore import table_fingerprints
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/restore_drill_v4"
STATE = DIRECTORY / "state.private.json"
PREFIX = "restore_20261102d_"
PIF_CONTROLS = {
    "0.4.1": ROOT / "local/e2e_real/pif",
    "0.5.0": ROOT / "local/e2e_real/pif050",
}


def docker(*arguments, timeout=120):
    result = subprocess.run(["docker", *arguments], capture_output=True, timeout=timeout)
    if result.returncode:
        save(
            DIRECTORY / "docker-error.private.json",
            {
                "operation": arguments[0],
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace"),
            },
        )
        raise RuntimeError("Project Docker operation failed; details remain private")
    return result.stdout


def stage(name):
    previous.DIRECTORY, previous.PREFIX = DIRECTORY, PREFIX
    old = sys.argv
    try:
        sys.argv = [__file__, name]
        previous.main()
    finally:
        sys.argv = old


def baseline():
    if DIRECTORY.exists() and not STATE.exists():
        # A sandbox/network interruption can precede creation of the state.
        # Preserve that partial preparation instead of deleting its evidence.
        DIRECTORY.rename(DIRECTORY.with_name(DIRECTORY.name + "-incomplete-" + uuid4().hex[:8]))
    stage("baseline")
    state = json.loads(STATE.read_text())
    state["restore_version"] = 4
    state["pif_controls"] = {version: str(home) for version, home in PIF_CONTROLS.items()}
    state["source050_states"] = {}
    config = DIRECTORY / "source/configuration"
    for name in ["source050", "source050-real"]:
        source = ROOT / "local/e2e_real" / name
        filename = name + ".private.json"
        shutil.copy2(source / "state.private.json", config / filename)
        state["source050_states"][name] = filename
        shutil.copytree(source / "app-runtime", config / (name + "-app-runtime"))
    for name in ["document_inventory.private.json", "paperless_import.private.json"]:
        shutil.copy2(ROOT / "local/e2e_real" / name, config / name)
    releases = DIRECTORY / "source/pif_releases"
    for name in [
        "release-0.5.0.json",
        "personal_ingestion_framework-0.5.0-py3-none-any.whl",
        "pif_sdk-0.3.3-py3-none-any.whl",
    ]:
        shutil.copy2(ROOT / "local/pif-releases" / name, releases / name)
    save(STATE, state)
    print(
        json.dumps({"stage": "v4_prepared", "databases": len(state["original_databases"]), "pif_controls": 2})
    )


def cold_checkpoint():
    state = json.loads(STATE.read_text())
    if state.get("cold_checkpoint_complete"):
        raise RuntimeError("Preserve the completed checkpoint; do not overwrite it")
    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    writers = [
        n
        for n in active
        if n.startswith("pdkp-")
        and (n.endswith(("-api", "-mcp", "-sync", "-worker")) or n == "pdkp-lab-paperless-1")
    ]
    assert "pdkp-lab-paperless-1" in writers and all(
        "postgres" not in n and "ollama" not in n for n in writers
    )
    journal = {"originally_running": writers, "restart_required": True, "writers_stopped": False}
    save(DIRECTORY / "maintenance.private.json", journal)
    metadata = DIRECTORY / "source/deployment_metadata"
    metadata.mkdir(mode=0o700)
    for name in [n for n in active if n.startswith("pdkp-")]:
        info = json.loads(docker("inspect", name))[0]
        save(metadata / (name + ".private.json"), info)
    print(
        json.dumps(
            {
                "stage": "maintenance_start",
                "project_services": len(writers),
                "unrelated_services_included": False,
            }
        ),
        flush=True,
    )
    try:
        first = [n for n in writers if n != "pdkp-lab-paperless-1"]
        docker("stop", "--time", "30", *first, timeout=90)
        tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
        with httpx.Client(
            base_url="http://127.0.0.1:18080",
            trust_env=False,
            timeout=15,
            headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"]},
        ) as client:
            tasks = client.get("/api/tasks/", params={"page_size": 100}).json()["results"]
            if any(t.get("status") in {"pending", "started"} for t in tasks):
                raise RuntimeError("Drain Paperless tasks before the cold checkpoint")
            response = client.get("/api/documents/", params={"page_size": 1})
            response.raise_for_status()
            assert response.json()["count"] == state["paperless_document_count"]
        docker("stop", "--time", "60", "pdkp-lab-paperless-1", timeout=90)
        journal["writers_stopped"] = True
        save(DIRECTORY / "maintenance.private.json", journal)
        stage("freeze-counts")
        state = json.loads(STATE.read_text())
        state["before_hashes"] = {name: table_fingerprints(name) for name in state["original_databases"]}
        for name in ["media", "data", "consume", "export"]:
            target = DIRECTORY / "source" / ("paperless_" + name)
            docker("cp", "pdkp-lab-paperless-1:/usr/src/paperless/" + name + "/.", str(target))
        for name in state["original_databases"]:
            output = DIRECTORY / "source/database_exports" / (name + ".dump")
            with output.open("wb") as stream:
                result = subprocess.run(
                    ["pg_dump", "--format=custom", "--no-owner", "--no-acl"],
                    env=pg_environment(admin_dsn(name)),
                    stdout=stream,
                    stderr=subprocess.PIPE,
                    timeout=120,
                )
            if result.returncode:
                raise RuntimeError("Native PostgreSQL dump failed")
        for version, home in PIF_CONTROLS.items():
            environment = dict(
                os.environ, PYTHONPATH=str(ROOT / ("local/pif-runtime-" + version)), PIF_HOME=str(home)
            )
            environment.pop("PIF_CONTROL_DSN", None)
            output = DIRECTORY / "source/pif_control" / ("control-" + version + ".tar.gz")
            result = subprocess.run(
                [sys.executable, "-m", "pif.cli", "backup", str(output)],
                env=environment,
                capture_output=True,
                timeout=120,
            )
            if result.returncode:
                save(
                    DIRECTORY / ("pif-" + version + "-error.private.json"),
                    {
                        "stdout": result.stdout.decode(errors="replace"),
                        "stderr": result.stderr.decode(errors="replace"),
                    },
                )
                raise RuntimeError("Official PIF checkpoint failed")
        state["cold_checkpoint_complete"] = True
        save(STATE, state)
        print(
            json.dumps(
                {
                    "stage": "cold_checkpoint_complete",
                    "databases": len(state["original_databases"]),
                    "paperless_directories": 4,
                    "pif_controls": 2,
                }
            ),
            flush=True,
        )
    finally:
        ordered = (
            ["pdkp-lab-paperless-1"]
            + [n for n in writers if n != "pdkp-lab-paperless-1" and not n.endswith("-sync")]
            + [n for n in writers if n.endswith("-sync")]
        )
        docker("start", *ordered)
        journal["restart_required"] = False
        save(DIRECTORY / "maintenance.private.json", journal)
        print(json.dumps({"stage": "project_services_restarted", "services": len(ordered)}), flush=True)


def restore_sql():
    state = json.loads(STATE.read_text())
    assert state["cold_checkpoint_complete"] and state["verified"]
    stage("create")
    for source, target in state["restored_databases"].items():
        path = DIRECTORY / "verified/database_exports" / (source + ".dump")
        result = subprocess.run(
            ["pg_restore", "--exit-on-error", "--no-owner", "--no-acl", "-d", target, str(path)],
            env=pg_environment(admin_dsn(target)),
            capture_output=True,
            timeout=120,
        )
        if result.returncode:
            raise RuntimeError("Native restore into a new database failed")
    assert all(
        table_fingerprints(target) == state["before_hashes"][source]
        for source, target in state["restored_databases"].items()
    )
    stage("sql-verify")
    print(
        json.dumps(
            {"stage": "all_restored_sql_value_hashes_match", "databases": len(state["restored_databases"])}
        )
    )


def main():
    os.umask(0o077)
    configure()
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "stage", choices=["baseline", "cold", "encrypt", "restore-sql", "configure", "verify", "copy-sandisk"]
    )
    args = parser.parse_args()
    if args.stage == "baseline":
        baseline()
    elif args.stage == "cold":
        cold_checkpoint()
    elif args.stage == "restore-sql":
        restore_sql()
    elif args.stage == "copy-sandisk":
        state = json.loads(STATE.read_text())
        archive = DIRECTORY / "encrypted" / state["archive"]
        target = copy_offsite(
            archive, Path("/mnt/sdisk-ssd-ext/personal-document-knowledge-platform/backups")
        )
        print(json.dumps({"stage": "sandisk_verified", "archive": target.name, "keys_copied": False}))
    else:
        if args.stage == "encrypt":
            assert json.loads(STATE.read_text())["cold_checkpoint_complete"]
        stage(args.stage)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/restore_v4_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True
        )
        raise SystemExit(1) from None
