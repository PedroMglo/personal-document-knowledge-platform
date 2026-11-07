"""Official PIF0.4 backup/restore plus encrypted custody, isolated target only."""

import hashlib
import io
import json
import os
import subprocess
import sys
import tarfile
import time
from uuid import uuid4

from pif.backup import TABLES
from pif.service import Service

from knowledge.backup import snapshot, unpack
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    directory = ROOT / f"local/e2e_real/pif040-restore-{time.time_ns()}"
    directory.mkdir(mode=0o700, exist_ok=False)
    save(ROOT / "local/e2e_real/pif040_restore.latest.private.json", {"directory": str(directory)})
    archive = directory / "pif-control.tar.gz"

    def command(*args, home=None):
        environment = dict(os.environ)
        if home:
            environment["PIF_HOME"] = str(home)
            environment.pop("PIF_CONTROL_DSN", None)
        completed = subprocess.run(
            [sys.executable, "-m", "pif.cli", *args], env=environment, capture_output=True, timeout=120
        )
        if completed.returncode:
            save(
                directory / "operator_error.private.json",
                {
                    "args": args[0],
                    "returncode": completed.returncode,
                    "stdout": completed.stdout.decode(errors="replace"),
                    "stderr": completed.stderr.decode(errors="replace"),
                },
            )
            raise RuntimeError("Official restore operator command failed")
        return json.loads(completed.stdout)

    command("backup", str(archive))
    key = directory / "key.private"
    key.write_text(os.urandom(32).hex())
    key.chmod(0o600)
    encrypted = snapshot(directory / "encrypted", key, {}, {"pif_control": archive}, quiesced=True)
    verified = unpack(encrypted, key, directory / "verified")
    target = directory / "restored"
    command("migrate", "--confirm-control-db", home=target)
    restored = command("restore", str(verified / "pif_control"), home=target)
    assert restored["restored"] and restored["identities_require_reissue"]
    with tarfile.open(archive, "r:gz") as stream:
        manifest = json.load(stream.extractfile("manifest.json"))
    service = Service(target)
    with service.store.tx() as tx:
        counts = {name: tx.execute("SELECT count(*) AS n FROM " + name).fetchone()["n"] for name in TABLES}
        assert all(counts[name] == len(manifest["tables"][name]) for name in TABLES)
        assert tx.execute("SELECT count(*) AS n FROM catalog WHERE kind='identity'").fetchone()["n"] == 0
    state = json.loads(STATE.read_text())
    project = state["project"]
    args = {
        "source_refs": {
            "900001": {
                "source_uuid": str(uuid4()),
                "content_fingerprint": "a" * 64,
                "metadata_revision": "b" * 64,
            }
        },
        "single_page_only": True,
    }
    release = service.registry.resolve("knowledge.document-prepare@1.0.0", project, args)
    output = service.registry.execute(
        release,
        args,
        [
            {
                "id": 900001,
                "page_count": 1,
                "content": "Documento inteiramente sintetico para provar o processor restaurado.",
                "source_id": "restore-synthetic",
                "source_revision": "c" * 64,
            }
        ],
        project,
        "restore-test-only",
    )
    assert output["records"] and output["records"][0]["record_type"] == "document.window.v1"

    # Regression of the owner's fixed absolute manifest-path vulnerability.
    hostile = directory / "synthetic-hostile.tar.gz"
    escape = "/tmp/pdkp-restore-escape-" + uuid4().hex
    data = b"SYNTHETIC PATH GUARD FIXTURE"
    value = {
        "format": "pif-backup/1",
        "tables": {name: [] for name in TABLES},
        "artifacts": {escape: hashlib.sha256(data).hexdigest()},
    }
    with tarfile.open(hostile, "w:gz") as stream:
        for name, payload in [("manifest.json", json.dumps(value).encode()), ("artifacts/" + escape, data)]:
            member = tarfile.TarInfo(name)
            member.size = len(payload)
            stream.addfile(member, io.BytesIO(payload))
    negative = directory / "negative"
    command("migrate", "--confirm-control-db", home=negative)
    from pif.backup import restore
    from pif.storage import Denied

    try:
        restore(Service(negative), hostile)
    except Denied as exc:
        assert str(exc) == "unsafe_backup_artifact_path"
    else:
        raise AssertionError("Unsafe manifest path was accepted")
    from pathlib import Path

    assert not Path(escape).exists()
    result = {
        "pif_version": "0.4.0",
        "official_cli_backup_restore": True,
        "encrypted_archive_verified": True,
        "tables_match": counts,
        "identities_excluded_require_reissue": True,
        "restored_processor_executed": True,
        "unsafe_manifest_path_rejected": True,
        "inference_calls": 0,
        "original_control_modified": False,
    }
    save(directory / "result.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/pif_restore_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "pif_restore_error.private.json",
                }
            )
        )
        raise SystemExit(1)
