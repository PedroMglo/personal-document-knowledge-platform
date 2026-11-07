"""Knowledge callback for an operator-quiesced official PIF checkpoint.

The PIF owner must hold maintenance/admission closed around this callback.
This script never drains/operates the PIF engine, reads its control credentials
or creates restore databases. The outer operation pauses the Knowledge reconciler.
"""

import argparse
import fcntl
import json
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from knowledge.backup import copy_offsite, file_digest, key_bytes, retain, snapshot, unpack
from knowledge.config import Registry
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY, STATE

RUNNING = ["pdkp-production-paperless-1", "pdkp-production-api-1", "pdkp-production-mcp-1"]
PIF_DIRECTORY = Path("/home/pmglo/_projects/personal-ingestion-framework-v0.2/.pif/production")
BACKUPS = DIRECTORY / "daily-backups"
EXTERNAL = Path("/mnt/sdisk-ssd-ext")
CONFIG_FILES = [
    "domains.yaml", "identities.json", "credentials.private.json", "api.runtime.json", "mcp.runtime.json",
    "sync.runtime.json", "paperless.compose.private.env", "app-preparation.private.json",
    "database-application.private.json", "paperless-cutover.private.json",
]


def durable_json(path, value):
    temporary = path.with_name(path.name + ".pending")
    with temporary.open("w") as stream:
        os.chmod(temporary, 0o600)
        json.dump(value, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private_file(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise ValueError("Required private regular file unavailable")


def prepare_configuration(destination):
    for name in CONFIG_FILES:
        source = DIRECTORY / name
        private_file(source)
        shutil.copyfile(source, destination / name)
    # Leaf client identities and reviewed project inputs only. The recovery key,
    # CA private key and short-lived PIF bearer files are deliberately excluded.
    tls = DIRECTORY / "tls"
    assert tls.is_dir() and not tls.is_symlink()
    for role in tls.iterdir():
        assert role.is_dir() and not role.is_symlink()
        target = destination / "tls" / role.name
        target.mkdir(mode=0o700, parents=True)
        for name in ["ca.crt", "tls.crt", "tls.key"]:
            private_file(role / name)
            shutil.copyfile(role / name, target / name)
    secrets = destination / "paperless-secrets"
    secrets.mkdir(mode=0o700)
    for name in ["paperless_db_password", "paperless_secret_key"]:
        source = ROOT / "local/secrets" / name
        private_file(source)
        shutil.copyfile(source, secrets / name)
    for source, name in [(ROOT / "local/operator/profiles.json", "operator-profiles.private.json"),
                         (DIRECTORY / "pif-bindings.json", "pif-bindings.private.json"),
                         (DIRECTORY / "pif-credential-refs.private.json", "pif-credential-refs.private.json"),
                         (DIRECTORY / "inference/plan.private.json", "inference-plan.private.json"),
                         (DIRECTORY / "inference/compose.private.env", "inference-compose.private.env")]:
        if source.exists():
            private_file(source)
            shutil.copyfile(source, destination / name)
    assert not any("backup-key" in path.name or path.name in {"ca.key", "root-ca.key"}
                   for path in destination.rglob("*")), "Recovery/CA private keys must stay separate"


def database_plan():
    private_file(STATE)
    state = json.loads(STATE.read_text())
    registry = Registry.load(DIRECTORY / "domains.yaml")
    paperless = json.loads((DIRECTORY / "paperless-cutover.private.json").read_text())
    assert paperless["status"] == "PASS"
    # Offline backup uses the existing domain owners: runtime identities cannot
    # read the migration ledger. These credentials never enter API/reconciler/PIF.
    # An unconfigured future domain refuses before any service is stopped.
    databases = {"paperless": paperless["paperless_dsn"],
                 registry.control_database: state["environment"]["CONTROL_MIGRATION_URL"]}
    for domain in registry.domains:
        if domain.enabled:
            databases[domain.database] = state["environment"][domain.migration_dsn_env]
    assert len(databases) == 2 + sum(domain.enabled for domain in registry.domains)
    from psycopg.conninfo import conninfo_to_dict

    for name, dsn in databases.items():
        params = conninfo_to_dict(dsn)
        assert params["dbname"] == name and params.get("port") == "5432"
    return databases


def systemd_environment():
    """Explicit same-UID IPC, including when the approved callback has no HOME."""
    directory = Path("/run/user") / str(os.getuid())
    assert directory.is_dir() and not directory.is_symlink() and directory.stat().st_uid == os.getuid()
    return {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "PYTHONDONTWRITEBYTECODE": "1", "XDG_RUNTIME_DIR": str(directory),
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=" + str(directory / "bus")}


def pif_stopped():
    for service in ["pif-api.service", "pif-worker.service"]:
        result = subprocess.run(["systemctl", "--user", "show", service, "--property=LoadState",
                                 "--property=ActiveState"], capture_output=True, text=True, timeout=10,
                                env=systemd_environment())
        properties = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
        if result.returncode or properties.get("LoadState") != "loaded" or properties.get("ActiveState") != "inactive":
            raise RuntimeError("Official PIF maintenance must keep both services stopped around callback")


def wait_readiness():
    with httpx.Client(trust_env=False, timeout=3) as client:
        for port, path, expected in [(18080, "/accounts/login/", 200), (18081, "/healthz", 200), (18082, "/mcp", 401)]:
            for _ in range(90):
                try:
                    if client.get(f"http://127.0.0.1:{port}" + path).status_code == expected:
                        break
                except httpx.TransportError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError("Knowledge restart readiness failed")


def recover_latest():
    pointer = BACKUPS / "latest.private.json"
    if not pointer.exists():
        print(json.dumps({"status": "NO_RECOVERY_NEEDED"}))
        return
    private_file(pointer)
    operation = Path(json.loads(pointer.read_text())["directory"])
    assert operation.parent == BACKUPS and not operation.is_symlink()
    path = operation / "maintenance.private.json"
    private_file(path)
    journal = json.loads(path.read_text())
    if not journal.get("restart_required"):
        print(json.dumps({"status": "NO_RECOVERY_NEEDED"}))
        return
    assert journal["originally_running"] == RUNNING and set(journal["images"]) == set(RUNNING)
    # A cutover needs its own recovery decision; never revive an older image.
    for name, expected in journal["images"].items():
        result = subprocess.run(["docker", "inspect", "--format", "{{.Image}}", name], capture_output=True, timeout=10)
        assert result.returncode == 0 and result.stdout.decode().strip() == expected
    errors = []
    for name in RUNNING:
        result = subprocess.run(["docker", "start", name], capture_output=True, timeout=90)
        if result.returncode:
            errors.append(name)
    if not errors:
        wait_readiness()
    journal.update(restart_required=bool(errors), restart_errors=errors, recovery_attempted=True)
    durable_json(path, journal)
    if errors:
        raise RuntimeError("Some recorded services require operator recovery")
    print(json.dumps({"status": "RECOVERED", "knowledge_services": len(RUNNING), "pif_operated": False}))


def retry_offsite():
    pointer = BACKUPS / "latest.private.json"
    private_file(pointer)
    operation = Path(json.loads(pointer.read_text())["directory"])
    assert operation.parent == BACKUPS and not operation.is_symlink()
    path = operation / "maintenance.private.json"
    private_file(path)
    journal = json.loads(path.read_text())
    assert journal["status"] in {"DEGRADED_OFFSITE_UNAVAILABLE", "PASS"} and not journal["restart_required"]
    assert Path(journal["archive"]).name == journal["archive"]
    archive = BACKUPS / "encrypted" / journal["archive"]
    private_file(archive)
    assert file_digest(archive) == journal["archive_sha256"], "Preserve a changed ciphertext for review"
    assert EXTERNAL.is_mount(), "Reconnect the authorized SanDisk; do not repeat the cold capture"
    destination = EXTERNAL / "personal-document-knowledge-platform/backups/daily"
    copied = destination / archive.name
    if copied.exists():
        assert file_digest(copied) == journal["archive_sha256"]
    else:
        copied = copy_offsite(archive, destination)
    assert file_digest(copied) == journal["archive_sha256"]
    retain(destination, 14)
    journal.update(status="PASS", offsite_verified=True, services_restarted=True,
                   offsite_completed_after_capture=True, key_copied=False, restore_databases_created=False)
    durable_json(path, journal)
    # Correct only the matching coordinator's degraded-offsite outcome. The
    # original command output is retained; no capture or service operation recurs.
    coordinator = DIRECTORY / "maintenance-operation.private.json"
    if coordinator.exists():
        value = json.loads(coordinator.read_text())
        receipt = DIRECTORY / value["directory"] / "checkpoint.private.json"
        command = DIRECTORY / value["directory"] / "knowledge-backup.private.json"
        if receipt.exists() and command.exists() and value.get("recovery_complete"):
            if (json.loads(receipt.read_text())["sha256"] == journal["checkpoint_sha256"]
                    and json.loads(command.read_text())["returncode"] == 2):
                value.update(status="PASS", offsite_completed_after_capture=True)
                durable_json(coordinator, value)
    print(json.dumps({"status": "PASS", "archive": archive.name, "sha256": journal["archive_sha256"],
                      "offsite_verified": True, "database_dump_repeated": False, "services_stopped": False}))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoint", "--pif-checkpoint", dest="checkpoint", type=Path)
    parser.add_argument("--checkpoint-sha256", "--pif-checkpoint-sha256", dest="checkpoint_sha256")
    parser.add_argument("--quiesced-by-pif-owner", action="store_true")
    parser.add_argument("--recover-latest", action="store_true")
    parser.add_argument("--retry-offsite", action="store_true")
    args = parser.parse_args()
    BACKUPS.mkdir(mode=0o700, exist_ok=True)
    lock = (BACKUPS / "callback.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if args.retry_offsite:
        assert not args.recover_latest and not args.checkpoint and not args.checkpoint_sha256 and not args.quiesced_by_pif_owner
        retry_offsite()
        return
    if args.recover_latest:
        assert not args.checkpoint and not args.checkpoint_sha256 and not args.quiesced_by_pif_owner
        recover_latest()
        return
    assert args.checkpoint and args.checkpoint_sha256 and args.quiesced_by_pif_owner
    pointer = BACKUPS / "latest.private.json"
    if pointer.exists():
        prior = Path(json.loads(pointer.read_text())["directory"])
        assert prior.parent == BACKUPS
        previous = json.loads((prior / "maintenance.private.json").read_text())
        assert not previous.get("restart_required"), "Recover the previous maintenance journal first"
    checkpoint = args.checkpoint
    private_file(checkpoint)
    assert checkpoint.parent == PIF_DIRECTORY / "checkpoints" and not checkpoint.is_symlink()
    assert file_digest(checkpoint) == args.checkpoint_sha256
    key = DIRECTORY / "backup-key.private"
    private_file(key)
    key_bytes(key)
    databases = database_plan()
    pif_stopped()
    operation = BACKUPS / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    operation.mkdir(mode=0o700)
    journal_path = operation / "maintenance.private.json"

    def docker(*arguments, input=None):
        result = subprocess.run(["docker", *arguments], input=input, capture_output=True, timeout=180)
        if result.returncode:
            durable_json(operation / "docker-error.private.json", {
                "stdout": result.stdout.decode(errors="replace"), "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Knowledge backup command failed; diagnostics remain private")
        return result.stdout

    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    assert "pdkp-production-reconciler-1" not in active, "Pause the reconciler before PIF maintenance"
    assert set(RUNNING) <= set(active), "Recover an incomplete deployment before a fresh scheduled backup"
    journal = {"status": "PREPARING", "originally_running": RUNNING, "restart_required": False,
               "checkpoint_sha256": args.checkpoint_sha256, "databases": sorted(databases),
               "images": {name: docker("inspect", "--format", "{{.Image}}", name).decode().strip() for name in RUNNING}}
    durable_json(journal_path, journal)
    durable_json(BACKUPS / "latest.private.json", {"directory": str(operation)})
    probe = """
import os,json
from pathlib import Path
for name in ['PAPERLESS_SECRET_KEY','PAPERLESS_DBPASS']:
    os.environ[name]=Path(os.environ[name+'_FILE']).read_text().strip()
os.environ.setdefault('DJANGO_SETTINGS_MODULE','paperless.settings')
import django; django.setup()
from paperless.celery import app
from django.conf import settings
import redis
i=app.control.inspect(timeout=3)
counts={}
for name in ['active','reserved','scheduled']:
    workers=getattr(i,name)()
    assert workers
    counts[name]=sum(len(v) for v in workers.values())
r=redis.Redis.from_url(settings.CELERY_BROKER_URL)
counts['queued']=sum(r.llen(k) for k in r.scan_iter() if r.type(k)==b'list')
counts['unacked']=r.hlen('unacked')
print(json.dumps(counts))
"""
    drain = json.loads(docker("exec", RUNNING[0], "python", "-c", probe))
    assert not any(drain.values()), "Paperless work is pending; retry at the next maintenance window"
    journal.update(status="QUIESCING", restart_required=True, paperless_drain=drain)
    durable_json(journal_path, journal)

    def interrupted(signum, frame):
        raise InterruptedError("Maintenance callback interrupted")

    signal.signal(signal.SIGTERM, interrupted)
    archive = None
    restart_errors = []
    try:
        docker("stop", "--time", "30", *RUNNING[1:])
        docker("stop", "--time", "60", RUNNING[0])
        # Close the upload race between inspecting Celery and stopping its producer.
        queue_check = "local n=0; local cursor='0'; repeat local r=redis.call('SCAN',cursor,'COUNT',100); cursor=r[1]; for _,k in ipairs(r[2]) do local t=redis.call('TYPE',k)['ok']; if t=='list' then n=n+redis.call('LLEN',k) end end until cursor=='0'; return n+redis.call('HLEN','unacked')"
        assert int(docker("exec", "pdkp-production-broker-1", "valkey-cli", "--raw", "EVAL", queue_check, "0")) == 0
        pif_stopped()
        with tempfile.TemporaryDirectory(prefix=".capture-", dir=operation) as temporary:
            stage = Path(temporary)
            configuration = stage / "configuration"
            configuration.mkdir(mode=0o700)
            prepare_configuration(configuration)
            images = {name: docker("inspect", "--format", "{{.Image}}", name).decode().strip()
                      for name in [*RUNNING, "pdkp-inference-ollama-1", "pdkp-inference-relay-1"]}
            durable_json(configuration / "images.private.json", images)
            files = {"configuration": configuration, "pif_control_checkpoint": checkpoint}
            for name in ["media", "data", "consume", "export"]:
                target = stage / ("paperless_" + name)
                target.mkdir(mode=0o700)
                docker("cp", RUNNING[0] + ":/usr/src/paperless/" + name + "/.", str(target))
                files["paperless_" + name] = target
            staged_archive = snapshot(stage / "ciphertext", key, databases, files, quiesced=True)
            with tempfile.TemporaryDirectory(prefix=".verify-", dir=operation) as temporary:
                verified = unpack(staged_archive, key, Path(temporary) / "verified")
                assert file_digest(verified / "pif_control_checkpoint") == args.checkpoint_sha256
                manifest = json.loads((verified / "manifest.json").read_text())
                journal["manifest_files"] = len(manifest["files"])
            assert file_digest(checkpoint) == args.checkpoint_sha256
            pif_stopped()
            published = BACKUPS / "encrypted"
            published.mkdir(mode=0o700, exist_ok=True)
            archive = published / staged_archive.name
            # Publish only an authenticated complete archive, atomically and
            # without replacing an existing name. Crashed scratch is not retained
            # or advertised as a valid restore point.
            os.link(staged_archive, archive)
            staged_archive.unlink()
        journal.update(status="SNAPSHOT_VERIFIED", archive=archive.name, archive_sha256=file_digest(archive))
        durable_json(journal_path, journal)
    finally:
        for name in RUNNING:
            try:
                docker("start", name)
            except BaseException as exc:
                restart_errors.append({"service": name, "error_type": type(exc).__name__})
        journal.update(restart_required=bool(restart_errors), restart_errors=restart_errors)
        durable_json(journal_path, journal)
    assert archive is not None and not restart_errors, "Recover the recorded services before resuming ingestion"
    try:
        wait_readiness()
    except Exception:
        journal.update(status="RECOVERY_REQUIRED", restart_required=True)
        durable_json(journal_path, journal)
        raise
    retain(BACKUPS / "encrypted", 7)
    if not EXTERNAL.is_mount():
        journal.update(status="DEGRADED_OFFSITE_UNAVAILABLE", services_restarted=True)
        durable_json(journal_path, journal)
        print(json.dumps({"status": journal["status"], "local_ciphertext_verified": True, "services_restarted": True}))
        raise SystemExit(2)
    destination = EXTERNAL / "personal-document-knowledge-platform/backups/daily"
    copied = copy_offsite(archive, destination)
    assert file_digest(copied) == file_digest(archive)
    retain(destination, 14)
    journal.update(status="PASS", services_restarted=True, offsite_verified=True,
                   key_copied=False, restore_databases_created=False)
    durable_json(journal_path, journal)
    print(json.dumps({name: journal[name] for name in ["status", "archive", "archive_sha256", "databases",
                                                      "services_restarted", "offsite_verified", "restore_databases_created"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # No SQL/HTTP/PDF data or secret-bearing exception text enters journald.
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
