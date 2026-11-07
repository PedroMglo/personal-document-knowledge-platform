"""Encrypted configuration complement to the already verified full backup.

No database/volume snapshot, service stop, CA private key or recovery-key export.
Stable copied inputs are hashed before encryption; ciphertext is checked on the
separate authorized SanDisk. This complement is not a new full recovery point.
"""

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from knowledge.backup import copy_offsite, file_digest, snapshot, unpack
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY


def main():
    os.umask(0o077)
    access = json.loads((DIRECTORY / "private-access-candidate-20261103/application/journal.private.json").read_text())
    assert access["status"] == "PASS"
    full = json.loads((DIRECTORY / "daily-backups/latest.private.json").read_text())
    image = json.loads((DIRECTORY / "application-image.latest.private.json").read_text())
    update = json.loads((Path(image["directory"]) / "result.private.json").read_text())
    assert update["status"] == "PASS"
    external = Path("/mnt/sdisk-ssd-ext")
    assert external.is_mount(), "Reconnect the authorized separate filesystem"
    key = DIRECTORY / "backup-key.private"
    assert key.is_file() and not key.is_symlink() and key.stat().st_mode & 0o077 == 0
    directory = DIRECTORY / ("configuration-backup-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)
    source = directory / "stable-input"
    source.mkdir(mode=0o700)
    files = {name: DIRECTORY / name for name in ["domains.yaml", "identities.json", "credentials.private.json",
        "api.runtime.json", "mcp.runtime.json", "sync.runtime.json", "paperless.compose.private.env",
        "pif-bindings.json", "pif-credential-refs.private.json", "maintenance-plan.private.json",
        "key-custody.private.json", "inference/plan.private.json", "inference/compose.private.env",
        "inference/deployment.private.json"]}
    files["operator-profiles.private.json"] = ROOT / "local/operator/profiles.json"
    maintenance = json.loads((DIRECTORY / "maintenance-plan.private.json").read_text())
    if maintenance.get("version") == 2:
        from scripts.pif_backup_contract import validate

        validate(maintenance, require_trusted=True)
        files["callback-approved-manifest.private.json"] = Path(maintenance["callback_manifest"])
        files["callback-approved-entrypoint"] = Path(maintenance["callback_entrypoint"])
    for path in (DIRECTORY / "tls").rglob("*"):
        if path.is_file():
            if path.name in {"client.csr", "client.ext"}:
                continue  # Renewal intermediates; only the deployed leaf identity is needed.
            assert path.name in {"tls.key", "tls.crt", "ca.crt"}, "Only application leaf identities, never a CA key"
            files[str(path.relative_to(DIRECTORY))] = path
    before = {name: file_digest(path) for name, path in files.items()}
    for name, path in files.items():
        assert path.is_file() and not path.is_symlink(), "Only explicit regular configuration files"
        target = source / name
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        target.chmod(0o600)
    assert before == {name: file_digest(path) for name, path in files.items()}, "Configuration changed during copying"
    assert before == {name: file_digest(source / name) for name in files}
    save(source / "context.private.json", {"kind": "configuration-complement-only", "full_backup": full,
        "image": update["image"], "https_verification": access, "files": before,
        "database_snapshot_included": False, "recovery_key_included": False, "ca_private_key_included": False})
    # Only the immutable, verified configuration copies are being snapshotted.
    archive = snapshot(directory / "archive", key, {}, {"configuration": source}, quiesced=True)
    verified = unpack(archive, key, directory / "verified")
    manifest = json.loads((verified / "manifest.json").read_text())
    copied = copy_offsite(archive, external / "personal-document-knowledge-platform/configuration")
    assert file_digest(archive) == file_digest(copied)
    result = {"status": "PASS", "kind": "configuration-complement-only", "archive": archive.name,
        "files": len(manifest["files"]), "sha256": file_digest(archive), "sandisk_sha256_matches": True,
        "full_database_backup_repeated": False, "independent_key_custody": "OWNER_CONFIRMED_PRODUCTION",
        "pif_bearer_values_included": False,
        "ca_private_key_included": False, "recovery_key_copied": False}
    save(directory / "result.private.json", result)
    save(DIRECTORY / "configuration-backup.latest.private.json", {"directory": str(directory)})
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "configuration-backup-error.private.json", {"type": type(exc).__name__,
                                                                  "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
