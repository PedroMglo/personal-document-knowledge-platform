"""Coupled cold backup of the four approved databases and new Paperless archive.

Restores SQL only to new disposable databases on the existing 55439 server.
Copies only ciphertext to the authorized SanDisk. Does not start restored PIF
pipelines, copy the CA private key or claim independent recovery-key custody.
"""

import argparse
import json
import os
import secrets
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from knowledge.backup import copy_offsite, file_digest, restore_new_databases, snapshot, unpack
from knowledge.config import Registry
from scripts.e2e_pif_prepare import save
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY, STATE
from scripts.production_paperless import fingerprint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--finish", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    if args.finish:
        finish(args.finish.resolve())
        return
    state = json.loads(STATE.read_text())
    paperless = json.loads((DIRECTORY / "paperless-cutover.private.json").read_text())
    assert paperless["status"] == "PASS"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = DIRECTORY / ("backup-" + stamp)
    directory.mkdir(mode=0o700)
    save(DIRECTORY / "backup.latest.private.json", {"directory": str(directory)})
    key = DIRECTORY / "backup-key.private"
    if not key.exists():
        key.write_text(secrets.token_hex(32))
        key.chmod(0o600)
    configuration = directory / "configuration"
    configuration.mkdir(mode=0o700)
    for name in ["domains.yaml", "identities.json", "credentials.private.json", "api.runtime.json",
                 "mcp.runtime.json", "sync.runtime.json", "paperless.compose.private.env",
                 "app-preparation.private.json", "database-application.private.json", "paperless-cutover.private.json"]:
        shutil.copyfile(DIRECTORY / name, configuration / name)
        (configuration / name).chmod(0o600)
    shutil.copytree(DIRECTORY / "tls", configuration / "tls")
    shutil.copytree(DIRECTORY / "reviewed-plan-20261102", configuration / "reviewed-plan")
    shutil.copytree(ROOT / "local/secrets", configuration / "paperless-secrets")
    shutil.copyfile(ROOT / "local/operator/profiles.json", configuration / "operator-profiles.private.json")
    databases = {"paperless": paperless["paperless_dsn"]}
    for name, variable in [("knowledge_control", "CONTROL_MIGRATION_URL"),
                           ("home_knowledge", "HOME_MIGRATION_URL"), ("personal_knowledge", "PERSONAL_MIGRATION_URL")]:
        databases[name] = state["environment"][variable]
    registry = Registry.load(DIRECTORY / "domains.yaml")
    assert set(databases) == {"paperless", registry.control_database, *[d.database for d in registry.domains if d.enabled]}, "Update the declarative backup plan for every enabled domain"

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True, timeout=120)
        if result.returncode:
            save(directory / "docker-error.private.json", {"stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Production backup operation failed; details remain private")
        return result.stdout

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
    drain = json.loads(docker("exec", "pdkp-production-paperless-1", "python", "-c", probe))
    assert not any(drain.values()), "Drain actual workers and broker first"
    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    assert "pdkp-production-reconciler-1" not in active, "Coordinate official PIF drain/backup before snapshotting an active ingestion deployment"
    services = [name for name in ["pdkp-production-api-1", "pdkp-production-mcp-1", "pdkp-production-paperless-1"] if name in active]
    assert len(services) == 3
    journal = {"originally_running": services, "restart_required": True, "drain_counts": drain}
    save(directory / "maintenance.private.json", journal)
    try:
        docker("stop", "--time", "30", *services[:2])
        docker("stop", "--time", "60", "pdkp-production-paperless-1")
        before = {name: fingerprint(dsn) for name, dsn in databases.items()}
        save(directory / "sql-before.private.json", before)
        files = {"configuration": configuration}
        for name in ["media", "data", "consume", "export"]:
            target = directory / ("paperless_" + name)
            target.mkdir(mode=0o700)
            docker("cp", "pdkp-production-paperless-1:/usr/src/paperless/" + name + "/.", str(target))
            files["paperless_" + name] = target
        archive = snapshot(directory / "encrypted", key, databases, files, quiesced=True)
        journal["archive_created"] = True
    finally:
        for name in ["pdkp-production-paperless-1", *services[:2]]:
            docker("start", name)
        journal["restart_required"] = False
        save(directory / "maintenance.private.json", journal)
    verified = directory / "verified"
    unpack(archive, key, verified)
    prefix = "restore_prod_" + stamp[:8] + "_" + uuid4().hex[:8] + "_"
    restored = {name: prefix + name for name in databases}
    save(directory / "restored-map.private.json", restored)
    names = restore_new_databases(verified, LAB_ADMIN, prefix)
    assert set(names) == set(restored.values())
    finish(directory)


def finish(directory):
    assert directory.parent == DIRECTORY and directory.name.startswith("backup-")
    maintenance = json.loads((directory / "maintenance.private.json").read_text())
    assert maintenance["restart_required"] is False and maintenance["archive_created"] is True
    before = json.loads((directory / "sql-before.private.json").read_text())
    restored = json.loads((directory / "restored-map.private.json").read_text())
    assert set(restored) == {"paperless", "knowledge_control", "home_knowledge", "personal_knowledge"}
    assert all(name.startswith("restore_prod_") for name in restored.values())
    archives = list((directory / "encrypted").glob("*.enc"))
    assert len(archives) == 1
    archive = archives[0]
    verified = directory / "verified"
    manifest = json.loads((verified / "manifest.json").read_text())
    assert all(file_digest(verified / name) == digest for name, digest in manifest["files"].items())
    from scripts.e2e_private_restore import admin_dsn

    for source, target in restored.items():
        assert fingerprint(admin_dsn(target)) == before[source]
    # The destination was explicitly selected by the owner; do not redirect if absent.
    destination = Path("/mnt/sdisk-ssd-ext/personal-document-knowledge-platform/backups")
    assert destination.is_dir() and os.path.ismount("/mnt/sdisk-ssd-ext")
    copied = destination / archive.name
    if copied.exists():
        assert file_digest(copied) == file_digest(archive), "Preserve a conflicting external file"
    else:
        copied = copy_offsite(archive, destination)
    report = {"status": "PASS", "archive": archive.name, "databases": len(restored),
              "sql_restored_to_new_disposable_databases": True, "all_table_value_hashes_match": True,
              "paperless_directories": 4, "encrypted_manifest_verified": True,
              "manifest_files": len(manifest["files"]), "sandisk_copy": str(copied),
              "sandisk_sha256_matches": file_digest(copied) == file_digest(archive),
              "key_copied_to_sandisk": False, "ca_private_key_included": False,
              "production_writers_restarted": True, "restored_web_service": "NOT_RUN",
              "pif_production_control": "NOT_DEPLOYED"}
    previous = directory / "result.private.json"
    if previous.exists():
        prior = json.loads(previous.read_text())
        for field in ["restored_web_service", "restored_document_count", "restored_all_document_rows",
                      "restored_active_document_rows", "restored_originals_verified", "restored_ocr_available",
                      "restored_private_reader_denied", "verified_files_preserved_as_immutable_copies"]:
            if field in prior:
                report[field] = prior[field]
    save(directory / "result.private.json", report)
    print(json.dumps({key:report[key] for key in ["status", "databases", "sql_restored_to_new_disposable_databases",
          "all_table_value_hashes_match", "paperless_directories", "encrypted_manifest_verified",
          "manifest_files", "key_copied_to_sandisk", "production_writers_restarted", "restored_web_service"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "backup-error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
