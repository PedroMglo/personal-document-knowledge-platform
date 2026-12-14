"""Inventory remaining PIF references in a PDKP source tree or release export."""

import argparse
import hashlib
import json
import os
import re
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from scripts.package_candidate import DIRECTORIES, SKIP

REQUIRED = {"pyproject.toml", "airflow/project.yml", "deploy/Containerfile.knowledge-airflow"}
OPERATIONAL = {*DIRECTORIES, "processors", "vendor"} - {"docs", "validation"}
FORMATS = {".bash", ".cfg", ".css", ".dockerignore", ".env", ".html", ".ini", ".js", ".json", ".lock", ".pth",
           ".py", ".service", ".sh", ".sql", ".timer", ".toml", ".txt", ".whl", ".yaml", ".yml", ".zsh"}
WHEEL_METADATA = {"METADATA", "entry_points.txt", "top_level.txt"}
LEGACY_NAMES = {"src/knowledge/legacy_knowledge.py", "src/knowledge/operator.py",
                "deploy/Containerfile.knowledge-sources", "scripts/run_daily_backup.py"}
RETIREMENT_MIGRATIONS = {"airflow/scripts/sql/008_home_archive_proposals.sql",
                         "airflow/scripts/sql/009_archive_domain_history.sql"}
RETIREMENT_TOOLS = {"scripts/airflow_archive_control.py", "scripts/airflow_cutover_report.py",
                    "airflow/scripts/pdkp_knowledge/archive_reviews.py", "scripts/audit_airflow_retirement.py",
                    "tests/test_airflow_retirement_audit.py"}
PIF = re.compile(r"(?<![a-z0-9])pif(?![a-z0-9])|\bPersonal Ingestion Framework\b", re.IGNORECASE)
LEGACY_CALL = re.compile(r"\b(?:knowledge\.operator|legacy_knowledge|run_daily_backup)(?![a-z0-9_])")


def project_sources(root):
    def fail_walk(error):
        raise error

    for candidate in sorted(root.iterdir()):
        if candidate.name in OPERATIONAL and candidate.is_symlink():
            raise ValueError(f"Refused linked source directory {candidate.name}")
        if candidate.name in OPERATIONAL and candidate.is_dir():
            for directory, subdirs, names in os.walk(candidate, onerror=fail_walk):
                subdirs[:] = sorted(name for name in subdirs if name not in SKIP
                                    and not name.endswith(".egg-info"))
                for name in subdirs:
                    linked = Path(directory) / name
                    if linked.is_symlink():
                        raise ValueError(f"Refused linked source directory {linked.relative_to(root)}")
                for name in sorted(names):
                    yield Path(directory) / name
        elif candidate.is_symlink() or candidate.is_file():
            yield candidate


def legacy_reference(text):
    return PIF.search(text) or LEGACY_CALL.search(text)


def wheel_references(data):
    with ZipFile(BytesIO(data)) as wheel:
        for member in wheel.infolist():
            if PIF.search(member.filename):
                return True
            directory, _, filename = member.filename.rpartition("/")
            metadata = directory.endswith(".dist-info") and filename in WHEEL_METADATA
            script = directory.endswith(".data/scripts")
            if not (metadata or script or filename.endswith((".py", ".pth"))):
                continue
            with wheel.open(member) as stream:
                for line in stream:
                    if metadata and filename == "METADATA" and not line.rstrip(b"\r\n"):
                        break
                    if legacy_reference(line.decode("utf-8", errors="replace")):
                        return True
    return False


def audit(root):
    if not all((root / entry).is_file() for entry in REQUIRED):
        raise ValueError("An exported PDKP source tree with the Airflow build definitions is required")
    references, baselines, digests = {}, {}, {}
    for path in project_sources(root):
        name = path.relative_to(root).as_posix()
        if any(marker in path.name for marker in (".private.", ".local.")):
            raise ValueError(f"Refused private or local material in {name}")
        if path.is_symlink():
            raise ValueError(f"Refused non-regular source member {name}")
        build_file = path.name.startswith(("Containerfile", "Dockerfile")) or path.name.endswith(".env.example")
        launcher = path.name in {"Makefile", "pre-commit", "pre-push"}
        if path.suffix not in FORMATS and not (build_file or launcher or path.stat().st_mode & 0o111 or PIF.search(name)):
            continue
        if not path.is_file():
            raise ValueError(f"Refused non-regular source member {name}")
        data = path.read_bytes()
        digests[name] = hashlib.sha256(data).hexdigest()
        if path.suffix == ".whl":
            found = wheel_references(data) or PIF.search(name)
            lines = []
        else:
            lines = [number for number, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1)
                     if legacy_reference(line)]
            found = bool(lines or PIF.search(name) or name in LEGACY_NAMES)
        if found:
            findings = baselines if name in RETIREMENT_MIGRATIONS | RETIREMENT_TOOLS else references
            findings[name] = lines
    digest = hashlib.sha256(json.dumps(digests, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"audited_files": len(digests), "audited_sha256": digest, "references": references,
            "retirement_procedures": baselines}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("tree", type=Path, help="PDKP checkout or extracted source release")
    args = parser.parse_args()
    try:
        report = audit(args.tree)
    except (BadZipFile, OSError, ValueError) as error:
        parser.exit(2, f"Retirement inventory failed: {error}\n")
    print(json.dumps(report, sort_keys=True))
    return int(bool(report["references"]))


if __name__ == "__main__":
    raise SystemExit(main())
