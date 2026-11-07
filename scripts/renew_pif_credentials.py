"""Explicit operator renewal via official PIF issuance/revocation commands.

Never invoked by API, worker, timer or document content. No control DSN is read
by Knowledge. The local owner tool issues the same four bounded identities;
the consumer verifies access, atomically adopts files, then requests revocation.
"""

import argparse
import fcntl
import hashlib
import json
import os
import signal
from datetime import datetime, timezone
from pathlib import Path

from pif_sdk import PIFClient

from scripts.daily_production_backup import durable_json
from scripts.pif_backup_contract import MAINTENANCE as NATIVE
from scripts.pif_backup_contract import PIF, PYTHON
from scripts.production_databases import DIRECTORY
from scripts.run_daily_backup import RECONCILER, execute

KEYS = DIRECTORY / "pif-identities"
ISSUED = PIF / ".pif/production/handoff/coord008/issued"
LATEST = DIRECTORY / "pif-renewal.latest.private.json"


def profiles(names):
    result = {}
    for key, name in names.items():
        domain, role = key.split(".")
        assert name.startswith("knowledge." + domain + "." + role) and Path(name).name == name
        path = ISSUED / (name + ".json")
        assert not path.is_symlink() and path.stat().st_mode & 0o077 == 0
        value = json.loads(path.read_text())
        scopes = {"catalog:read", "runs:read", "runs:write"} if role == "runner" else {"runs:read", "audit:read"}
        assert value["project_id"] == "knowledge." + domain and set(value["scopes"]) == scopes
        assert set(value["connections"]) == {"ref:knowledge_" + domain + "_" + driver + "_v1" for driver in ["paperless", "postgres", "llm", "embedding"]}
        assert value["endpoint"] == "https://pif.tailbdd92e.ts.net"
        assert value["core_sha256"] == "510fb415b0eb67f0fdc6c1a6fcc1f2b4fcf4411aef72a8033f34e5ca5fa61946"
        assert value["sdk_sha256"] == "56ce4af7894726dc3c7279b6488a857b84946944a2452e15826bdba8c6ee5f1f"
        expiry = datetime.fromtimestamp(value["expires_at"], timezone.utc) if isinstance(value["expires_at"], (int, float)) else datetime.fromisoformat(value["expires_at"].replace("Z", "+00:00"))
        assert (expiry - datetime.now(timezone.utc)).total_seconds() > 86400
        token = value["token"]
        assert 32 <= len(token) <= 512 and all(33 <= ord(char) <= 126 for char in token)
        result[key] = {**value, "expires_at_iso": expiry.isoformat(), "source_profile": name}
    return result


def verify(values):
    pointer = json.loads((DIRECTORY / "reconciler-activation.latest.private.json").read_text())
    runs = json.loads((Path(pointer["directory"]) / "result.private.json").read_text())["domains"]
    for key, value in values.items():
        domain, role = key.split(".")
        with PIFClient(value["endpoint"], value["token"], value["project_id"], timeout=30) as client:
            if role == "runner":
                inventory = client.request("GET", "/v1/inventory")
                assert inventory["project_id"] == value["project_id"]
            else:
                assert client.status(runs[domain]["run_id"])["state"] == "succeeded"
                assert isinstance(client.audit(runs[domain]["run_id"]), list)


def adopt(values):
    metadata = {"version": 1, "profiles": {}}
    for key, value in values.items():
        filename = key + ".token"
        temporary = KEYS / (filename + ".pending")
        with temporary.open("w") as stream:
            os.chmod(temporary, 0o600)
            stream.write(value["token"])
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, KEYS / filename)
        metadata["profiles"][key] = {"source_profile": value["source_profile"], "project": value["project_id"],
            "identity_id": value["identity_id"], "expires_at": value["expires_at_iso"], "file": filename}
    durable_json(KEYS / "metadata.private.json", metadata)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover", action="store_true", help="Validate current official profiles and resume; never issue another set")
    args = parser.parse_args()
    if (DIRECTORY / "pif-credential-refs.private.json").exists():
        print(json.dumps({"status": "OWNER_MANAGED_ROTATION", "new_identities_issued": False,
                          "authority": "PIF official rotation; consult docs/OPERATIONS.md"}))
        return
    lock = (DIRECTORY / "maintenance-coordinator.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def interrupted(signum, frame):
        raise InterruptedError("Operator credential renewal interrupted")

    signal.signal(signal.SIGTERM, interrupted)
    current = json.loads((KEYS / "metadata.private.json").read_text())
    if args.recover:
        journal_path = Path(json.loads(LATEST.read_text())["journal"])
        journal = json.loads(journal_path.read_text())
        values = profiles({key: value["source_profile"] for key, value in current["profiles"].items()})
        verify(values)
        adopt(values)
        directory = journal_path.parent
        if journal["reconciler_was_running"]:
            image = execute(["docker", "inspect", "--format", "{{.Image}}", RECONCILER], directory, "recover-image").decode().strip()
            assert image == journal["reconciler_image"]
            execute(["docker", "start", RECONCILER], directory, "recover-start")
        journal.update(status="RECOVERED_REVIEW_OLD_REVOCATIONS", recovery_complete=True)
        durable_json(journal_path, journal)
        print(json.dumps({"status": journal["status"], "new_identities_issued": False}))
        return
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = DIRECTORY / ("pif-renewal-" + stamp)
    directory.mkdir(mode=0o700)
    journal_path = directory / "journal.private.json"
    active = execute(["docker", "ps", "--format", "{{.Names}}"], directory, "running").decode().splitlines()
    journal = {"status": "PREPARED", "rotation": stamp, "recovery_complete": False,
        "reconciler_was_running": RECONCILER in active, "old_profiles": {key: value["source_profile"] for key, value in current["profiles"].items()},
        "credentials_adopted": False, "revoked_profiles": []}
    if RECONCILER in active:
        journal["reconciler_image"] = execute(["docker", "inspect", "--format", "{{.Image}}", RECONCILER], directory, "image").decode().strip()
    durable_json(journal_path, journal)
    durable_json(LATEST, {"journal": str(journal_path)})
    try:
        if RECONCILER in active:
            execute(["docker", "stop", "--time", "60", RECONCILER], directory, "pause")
        observed = json.loads(execute([str(PYTHON), str(NATIVE), "status"], directory, "pif-status"))
        assert observed["pending_runs"] == observed["running_sql"] == 0, "Finish current PIF jobs before renewing; never cancel them here"
        execute([str(PYTHON), str(PIF / "scripts/knowledge_onboarding.py"), "issue-production", "--rotation", stamp], directory, "official-issue")
        names = {key: "knowledge." + key + "." + stamp for key in current["profiles"]}
        values = profiles(names)
        assert len({hashlib.sha256(value["token"].encode()).hexdigest() for value in values.values()}) == 4
        verify(values)
        adopt(values)
        journal.update(credentials_adopted=True, status="NEW_IDENTITIES_VERIFIED_AND_ADOPTED")
        durable_json(journal_path, journal)
        for name in journal["old_profiles"].values():
            execute([str(PYTHON), str(NATIVE), "revoke", "--profile", name], directory, "revoke-" + name)
            journal["revoked_profiles"].append(name)
            durable_json(journal_path, journal)
        journal["status"] = "PASS"
    finally:
        if RECONCILER in active:
            execute(["docker", "start", RECONCILER], directory, "resume")
        journal["recovery_complete"] = True
        durable_json(journal_path, journal)
    print(json.dumps({"status": journal["status"], "identities": 4, "old_identities_revoked": len(journal["revoked_profiles"]),
                      "new_jobs_submitted": False, "source_permissions_changed": False}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
