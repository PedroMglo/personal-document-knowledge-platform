"""Deterministic source handoff, with no runtime data, credentials or models.

An unsigned QA archive is supplementary delivery, never a substitute for Git
history, release approval or backups of private operational data.
"""

import argparse
import gzip
import hashlib
import io
import json
import tarfile
from pathlib import Path

DIRECTORIES = [".github", ".githooks", "src", "db", "web", "contracts", "deploy", "config", "docs", "scripts", "processors", "tests", "vendor", "validation", "airflow"]
ROOT_FILES = ["README.md", "E2E_VALIDATION_REPORT.md", "CHANGELOG.md", "CONTRIBUTING.md", "SECURITY.md", "pyproject.toml", "uv.lock", "Makefile", ".dockerignore", ".gitignore", "requirements.qa-pif.txt"]
SKIP = {"__pycache__", ".pytest_cache", ".ruff_cache", "build", "dist", "node_modules"}
SUFFIXES = {".py", ".sql", ".yaml", ".yml", ".json", ".md", ".toml", ".js", ".css", ".html", ".txt", ".whl", ".svg", ".png", ".dot", ".mmd", ".service", ".timer"}
BUILD_FILES = {
    ".github/CODEOWNERS", ".githooks/pre-commit", ".githooks/pre-push",
    "airflow/.airflowignore", "airflow/requirements.lock",
    "airflow/dags/maintenance/.gitkeep", "airflow/dags/monitoring/.gitkeep",
    "airflow/dags/transformation/.gitkeep",
    "airflow/dbt/analyses/.gitkeep", "airflow/dbt/macros/.gitkeep",
    "airflow/dbt/models/intermediate/.gitkeep", "airflow/dbt/seeds/.gitkeep",
    "airflow/dbt/snapshots/.gitkeep",
    "airflow/tests/dags/.gitkeep",
    "deploy/Containerfile.knowledge", "deploy/Containerfile.paperless-pt",
    "deploy/Containerfile.knowledge-sources",
    "deploy/Containerfile.inference",
    "deploy/Containerfile.knowledge-sdk",
    "deploy/Containerfile.paperless-pt-offline", "deploy/.env.example", "config/office-images.example.env",
    "scripts/private_access_native.sh",
    "processors/home_ai/requirements.lock", "processors/document_ai/requirements.lock",
    "processors/home_ai/releases/1.1.0/requirements.lock",
    "processors/document_ai/releases/1.1.0/requirements.lock",
    "processors/document_ai/releases/1.1.1/requirements.lock",
}


def source_files():
    paths = [Path(name) for name in ROOT_FILES]
    for directory in DIRECTORIES:
        for path in sorted(Path(directory).rglob("*")):
            if not path.is_file() or any(part in SKIP or part.endswith(".egg-info") for part in path.parts):
                continue
            if path.suffix not in SUFFIXES and str(path) not in BUILD_FILES:
                continue
            if ".private." in path.name or ".local." in path.name:
                raise ValueError("Unexpected private configuration inside source allowlist")
            paths.append(path)
    if any(path.is_symlink() for path in paths):
        raise ValueError("Source handoff refuses symlinks")
    if not BUILD_FILES <= {str(path) for path in paths}:
        raise ValueError("Source handoff is missing required build definitions or processor locks")
    return sorted(set(paths))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    target = parser.parse_args().output
    if target.exists() or not target.name.endswith(".tar.gz"):
        raise ValueError("Choose a new .tar.gz output; preserve previous candidates")
    files = {str(path): path.read_bytes() for path in source_files()}
    manifest = {"kind": "unsigned-qa-source-candidate", "git_commit": None,
                "private_runtime_data_included": False,
                "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    files["SOURCE_MANIFEST.json"] = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w", format=tarfile.PAX_FORMAT) as archive:
            for name, data in sorted(files.items()):
                member = tarfile.TarInfo("pdkp/" + name)
                member.size = len(data)
                source = Path(name)
                member.mode = 0o755 if source.exists() and source.stat().st_mode & 0o111 else 0o644
                member.mtime = 0
                archive.addfile(member, io.BytesIO(data))
    with tarfile.open(target, "r:gz") as archive:
        members = archive.getmembers()
        assert len(members) == len(files)
        for member in members:
            assert member.isfile() and member.name.startswith("pdkp/")
            name = member.name.removeprefix("pdkp/")
            assert archive.extractfile(member).read() == files[name]
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_name(target.name + ".sha256").write_text(digest + "  " + target.name + "\n")
    print(json.dumps({"archive": str(target), "sha256": digest, "source_files": len(files) - 1,
                      "runtime_data_included": False, "manifest_verified": True}))


if __name__ == "__main__":
    main()
