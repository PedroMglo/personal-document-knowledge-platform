"""Encrypt exactly one owner-handed-off PIF checkpoint; never inspect its contents.

No SQL/PIF execution, recursive state capture, identities or recovery-key sharing.
The source SHA must be supplied by its owner; previous ciphertexts are preserved.
"""

import argparse
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from knowledge.backup import copy_offsite, file_digest, snapshot, unpack
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    assert re.fullmatch("[a-f0-9]{64}", args.expected_sha256)
    parent = Path("/home/pmglo/_projects/personal-ingestion-framework-v0.2/.pif/production")
    assert args.source.resolve().is_relative_to(parent.resolve())
    assert args.source.is_file() and not args.source.is_symlink() and args.source.stat().st_mode & 0o077 == 0
    assert file_digest(args.source) == args.expected_sha256
    external = Path("/mnt/sdisk-ssd-ext")
    assert external.is_mount(), "Authorized separate SanDisk must be mounted"
    directory = ROOT / "local/production/pif-checkpoints" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory.mkdir(mode=0o700, parents=True)
    key = ROOT / "local/production/backup-key.private"
    archive = snapshot(directory, key, {}, {"pif_control_checkpoint": args.source}, quiesced=True)
    with tempfile.TemporaryDirectory(dir=directory) as temporary:
        recovered = unpack(archive, key, Path(temporary) / "verified")
        assert file_digest(recovered / "pif_control_checkpoint") == args.expected_sha256
    assert file_digest(args.source) == args.expected_sha256
    copied = copy_offsite(archive, external / "personal-document-knowledge-platform/pif-control")
    assert file_digest(copied) == file_digest(archive)
    result = {"status": "PASS", "kind": "encrypted-official-pif-checkpoint",
              "checkpoint_sha256": args.expected_sha256, "archive": archive.name,
              "archive_sha256": file_digest(archive), "external_sha256_matches": True,
              "decryption_bytes_verified": True, "native_pif_restore_executed_here": False,
              "recovery_key_copied_or_shared": False, "source_modified": False}
    save(directory / "result.private.json", result)
    save(ROOT / "local/production/pif-checkpoint.latest.private.json", {"directory": str(directory)})
    print(json.dumps(result))


if __name__ == "__main__":
    main()
