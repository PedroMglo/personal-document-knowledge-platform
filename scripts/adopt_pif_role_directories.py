"""Adopt owner-published read-only credential directories, never copy tokens.

Only the Knowledge controller is recreated. API/Paperless, original documents,
PIF units/registry/control and role files are not modified.
"""

import copy
import json
import os
import subprocess
import time
from datetime import datetime, timezone

from knowledge.config import Registry
from knowledge.db import connection
from knowledge.pif_sync import credential
from scripts.daily_production_backup import durable_json
from scripts.lab_env import ROOT
from scripts.pif_backup_contract import PIF
from scripts.production_databases import DIRECTORY, STATE
from scripts.renew_pif_credentials import verify
from scripts.run_daily_backup import RECONCILER


def main():
    os.umask(0o077)
    target = DIRECTORY / "pif-credential-refs.private.json"
    assert not target.exists(), "Review the existing owner credential handoff instead of replacing it"
    directory = DIRECTORY / ("role-credential-adoption-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)
    source = PIF / ".pif/production/identities/current"
    roles, values = {}, {}
    binding_path = DIRECTORY / "pif-bindings.json"
    bindings = json.loads(binding_path.read_text())
    original_bindings = copy.deepcopy(bindings)
    environment = DIRECTORY / "paperless.compose.private.env"
    original_environment = environment.read_bytes()
    for domain in ["home", "personal"]:
        for role in ["runner", "verifier"]:
            key = domain + "." + role
            host = source / ("knowledge." + domain) / role
            assert host.is_dir() and not host.is_symlink() and host.stat().st_mode & 0o077 == 0
            token = credential(filename=str(host / "token"))
            profile = json.loads((host / "profile.json").read_text())
            expected_scopes = {"catalog:read", "runs:read", "runs:write"} if role == "runner" else {"runs:read", "audit:read"}
            assert profile["project_id"] == "knowledge." + domain and set(profile["scopes"]) == expected_scopes
            assert set(profile["connections"]) == {"ref:knowledge_" + domain + "_" + driver + "_v1" for driver in ["paperless", "postgres", "llm", "embedding"]}
            assert profile["token"] == token
            assert profile["core_sha256"] == "510fb415b0eb67f0fdc6c1a6fcc1f2b4fcf4411aef72a8033f34e5ca5fa61946"
            assert profile["sdk_sha256"] == "56ce4af7894726dc3c7279b6488a857b84946944a2452e15826bdba8c6ee5f1f"
            values[key] = profile
            container = "/run/pif-credentials/" + domain + "/" + role
            roles[key] = {"host_directory": str(host), "container_directory": container, "readonly": True}
            bindings["domains"][domain]["token_file" if role == "runner" else "verification_token_file"] = container + "/token"
    verify(values)
    compose = ["docker", "compose", "--env-file", str(ROOT / "config/office-images.example.env"), "--env-file", str(environment),
        "-p", "pdkp-production", "-f", str(ROOT / "deploy/compose.yaml"), "-f", str(ROOT / "deploy/compose.office.yaml"),
        "-f", str(ROOT / "deploy/compose.knowledge.yaml"), "--profile", "indexing"]

    def run(arguments):
        result = subprocess.run(arguments, capture_output=True, timeout=180)
        if result.returncode:
            durable_json(directory / "error.private.json", {"stdout": result.stdout.decode(errors="replace"), "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Role directory adoption failed; details remain private")
        return result.stdout

    registry = Registry.load(DIRECTORY / "domains.yaml")
    database = json.loads(STATE.read_text())
    with connection(database["environment"][registry.control_dsn_env]) as conn:
        before = {row["domain_id"]: row["pif_run_id"] for row in conn.execute(
            "SELECT DISTINCT ON(domain_id) domain_id,pif_run_id FROM pif_dispatches WHERE domain_id=ANY(%s) ORDER BY domain_id,created_at DESC", (["home", "personal"],))}
    run(["docker", "stop", "--time", "60", RECONCILER])
    durable_json(directory / "bindings-before.private.json", original_bindings)
    (directory / "compose-before.private.env").write_bytes(original_environment)
    try:
        lines = [line for line in original_environment.decode().splitlines() if not line.startswith("PDKP_PIF_CREDENTIALS_DIRECTORY=")]
        for key, role in roles.items():
            lines.append("PDKP_PIF_" + key.replace(".", "_").upper() + "_DIR=" + role["host_directory"])
        environment.write_text("\n".join(lines) + "\n")
        durable_json(binding_path, bindings)
        run([*compose, "config", "--quiet"])
        run([*compose, "up", "-d", "--no-deps", "--force-recreate", "reconciler"])
        for _ in range(150):
            with connection(database["environment"][registry.control_dsn_env]) as conn:
                rows = conn.execute("SELECT DISTINCT ON(domain_id) domain_id,pif_run_id,state FROM pif_dispatches WHERE domain_id=ANY(%s) ORDER BY domain_id,created_at DESC", (["home", "personal"],)).fetchall()
            if len(rows) == 2 and all(row["state"] == "active" and row["pif_run_id"] != before[row["domain_id"]] for row in rows):
                break
            time.sleep(1)
        else:
            raise RuntimeError("Owner-role controller did not complete its new configuration dispatches")
        info = json.loads(run(["docker", "inspect", RECONCILER]))[0]
        for role in roles.values():
            assert any(mount["Source"] == role["host_directory"] and mount["Destination"] == role["container_directory"]
                       and mount["RW"] is False for mount in info["Mounts"])
        durable_json(target, {"version": 1, "authority": "PIF_OWNER", "roles": roles})
        report = {"status": "PASS", "role_directories": 4, "mounted_readonly": True, "tokens_copied": False,
                  "dispatches": {row["domain_id"]: row["pif_run_id"] for row in rows}, "pif_control_credentials_in_consumer": False}
        durable_json(directory / "result.private.json", report)
        durable_json(DIRECTORY / "role-credential-adoption.latest.private.json", {"directory": str(directory)})
        print(json.dumps(report), flush=True)
    except BaseException:
        environment.write_bytes(original_environment)
        durable_json(binding_path, original_bindings)
        # Explicit deployment rollback to the previously approved four consumer
        # files. The new role mounts remain unused; no credentials/scopes change.
        override = directory / "rollback.private.yaml"
        import yaml

        override.write_text(yaml.safe_dump({"services": {"reconciler": {"volumes": [
            str(DIRECTORY / "pif-identities") + ":/run/pif-credentials:ro"]}}}))
        run([*compose, "-f", str(override), "up", "-d", "--no-deps", "--force-recreate", "reconciler"])
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
