"""Verify and stage a project-only official runtime, never install on the host.

Asset/digest verified against the official GitHub release API. No model weights
or private documents are downloaded, copied or sent over the network here.
"""

import hashlib
import json
import os
import tarfile
from pathlib import Path

VERSION = "0.24.0"
SHA256 = "15c5f8d66ba06e0d3b4719df8868612dbd66e14e82760929bb3552e1657cdcdb"
SIZE = 1198635318
ROOT = Path(__file__).resolve().parents[1] / "local/runtimes"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    os.umask(0o077)
    archive = ROOT / f"ollama-linux-amd64-{VERSION}.tar.zst"
    if archive.stat().st_size != SIZE or digest(archive) != SHA256:
        raise RuntimeError("Official runtime archive size/digest mismatch")
    destination = ROOT / f"ollama-{VERSION}"
    if destination.exists():
        raise RuntimeError("Preserve the existing staged runtime; choose an explicit new stage")
    destination.mkdir(mode=0o700)
    with tarfile.open(archive, mode="r:*") as source:
        source.extractall(destination, filter="data")
    executable = destination / "bin/ollama"
    library = destination / "lib/ollama"
    assert executable.is_file() and library.is_dir()
    manifest = {
        "version": VERSION,
        "source": f"https://github.com/ollama/ollama/releases/tag/v{VERSION}",
        "archive_sha256": SHA256,
        "archive_size": SIZE,
        "binary_sha256": digest(executable),
        "files": {
            str(p.relative_to(destination)): digest(p)
            for p in sorted(destination.rglob("*"))
            if p.is_file() and not p.is_symlink()
        },
        "host_modified": False,
        "weights_copied": False,
    }
    path = destination / "runtime-manifest.json"
    path.write_text(json.dumps(manifest, indent=2) + "\n")
    path.chmod(0o600)
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"}), flush=True)


if __name__ == "__main__":
    main()
