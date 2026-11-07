"""Start only the approved Knowledge controller after real P2 and offsite backup.

PIF alone runs ingestion. The controller uses the reviewed ephemeral template,
four rotating file credentials, mTLS and complete per-run audit, fail closed.
"""

import json
import os
import subprocess
import time
from datetime import datetime, timezone

from pif_sdk import PIFClient

from knowledge.config import Registry
from knowledge.db import connection
from knowledge.pif_sync import credential
from scripts.daily_production_backup import BACKUPS, durable_json
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY, STATE


def main():
    os.umask(0o077)
    for name in ["home.result.private.json", "personal.result.private.json", "clients.private.json"]:
        assert json.loads((DIRECTORY / "central-pilot-20261104" / name).read_text())["status"] == "PASS"
    backup = json.loads((BACKUPS / "latest.private.json").read_text())
    receipt = json.loads((ROOT / backup["directory"] / "maintenance.private.json").read_text())
    assert receipt["status"] == "PASS" and receipt["offsite_verified"] and not receipt["restart_required"]
    assert json.loads((DIRECTORY / "maintenance-operation.private.json").read_text())["recovery_complete"]
    assert json.loads((DIRECTORY / "pif-binding-preparation.private.json").read_text())["status"] == "PREPARED_NOT_STARTED"
    directory = DIRECTORY / ("reconciler-activation-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True, timeout=180)
        if result.returncode:
            durable_json(directory / "docker-error.private.json", {"stdout": result.stdout.decode(errors="replace"),
                         "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Production controller operation failed; details remain private")
        return result.stdout

    # Hardware readiness is required even if the initial allowlist has no source.
    assert subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
                          capture_output=True, timeout=10).returncode == 0
    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    assert "pdkp-production-reconciler-1" not in active
    registry = Registry.load(DIRECTORY / "domains.yaml")
    database = json.loads(STATE.read_text())
    os.environ.update(database["environment"])
    compose = ["compose", "--env-file", str(ROOT / "config/office-images.example.env"), "--env-file",
               str(DIRECTORY / "paperless.compose.private.env"), "-p", "pdkp-production",
               "-f", str(ROOT / "deploy/compose.yaml"), "-f", str(ROOT / "deploy/compose.office.yaml"),
               "-f", str(ROOT / "deploy/compose.knowledge.yaml"), "--profile", "indexing"]
    docker(*compose, "config", "--quiet")
    result = {"status": "STARTING", "production_source_acl_changed": False, "pif_engine_created": False}
    durable_json(directory / "result.private.json", result)
    try:
        docker(*compose, "up", "-d", "--no-deps", "reconciler")
        for _ in range(150):
            with connection(database["environment"][registry.control_dsn_env]) as conn:
                rows = conn.execute("SELECT DISTINCT ON(domain_id) domain_id,pif_run_id,state FROM pif_dispatches WHERE domain_id=ANY(%s) ORDER BY domain_id,created_at DESC", ([d.id for d in registry.domains],)).fetchall()
            if len(rows) == len(registry.domains) and all(row["state"] == "active" for row in rows):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Controller did not activate its initial PIF dispatches")
        outcomes = {}
        for domain in registry.domains:
            row = next(row for row in rows if row["domain_id"] == domain.id)
            with PIFClient("https://pif.tailbdd92e.ts.net", credential(filename=str(DIRECTORY / "pif-identities" / (domain.id + ".runner.token"))),
                           "knowledge." + domain.id, timeout=30) as client:
                status = client.status(row["pif_run_id"])
            assert status["state"] == "succeeded"
            with connection(domain.dsn()) as conn:
                counts = {name: conn.execute("SELECT count(*) AS n FROM " + table).fetchone()["n"] for name, table in
                          [("sources", "documents.sources"), ("chunks", "documents.chunks"), ("vectors", "search.chunk_embeddings")]}
            outcomes[domain.id] = {"run_id": row["pif_run_id"], "state": status["state"], "counts": counts}
        info = json.loads(docker("inspect", "pdkp-production-reconciler-1"))[0]
        assert info["HostConfig"]["ReadonlyRootfs"] and info["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
        result.update(status="PASS", domains=outcomes, restart_policy="unless-stopped", readonly_root=True,
                      local_ai_policy="GPU_ONLY_FAIL_CLOSED", archive_policy="EXPLICIT_NO_FALLBACK")
        durable_json(directory / "result.private.json", result)
        durable_json(DIRECTORY / "reconciler-activation.latest.private.json", {"directory": str(directory)})
        print(json.dumps(result), flush=True)
    except BaseException:
        docker("stop", "--time", "30", "pdkp-production-reconciler-1")
        result.update(status="FAILED_CONTROLLER_STOPPED_DATA_PRESERVED")
        durable_json(directory / "result.private.json", result)
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
