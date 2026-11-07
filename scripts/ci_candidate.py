"""Build-once release metadata. No documents, credentials or production I/O."""

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path

REPOSITORY = "PedroMglo/personal-document-knowledge-platform"
ARCHIVE = "knowledge-image.tar.gz"
SHA = re.compile(r"^[a-f0-9]{64}$")
COMMIT = re.compile(r"^[a-f0-9]{40}$")
TAG = re.compile(r"^v([0-9]+\.[0-9]+\.[0-9]+)(?:-rc\.[1-9][0-9]*)?$")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def critical_files():
    files = sorted(
        p
        for folder in ["db", "contracts", "vendor/pif-sdk"]
        for p in Path(folder).rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
    )
    files.append(Path("deploy/requirements.runtime.txt"))
    return {str(p): digest(p) for p in sorted(files)}


def verify(directory):
    directory = Path(directory)
    path = directory / "candidate.json"
    value = json.loads(path.read_text())
    assert set(value) == {
        "api_version",
        "repository",
        "ci_run_id",
        "commit",
        "version",
        "image_id",
        "image_archive",
        "archive_sha256",
        "archive_bytes",
        "critical_files",
        "dev_smoke_sha256",
        "checks",
        "local_acceptance_sha256",
    }
    assert value["api_version"] == "pdkp/candidate/v1" and value["repository"] == REPOSITORY
    assert COMMIT.fullmatch(value["commit"]) and re.fullmatch(r"sha256:[a-f0-9]{64}", value["image_id"])
    assert type(value["ci_run_id"]) is int and value["ci_run_id"] > 0
    assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", value["version"])
    assert value["image_archive"] == ARCHIVE and SHA.fullmatch(value["archive_sha256"])
    archive = directory / ARCHIVE
    assert archive.is_file() and not archive.is_symlink() and archive.stat().st_size == value["archive_bytes"]
    assert 0 < value["archive_bytes"] <= 2 * 1024**3 and digest(archive) == value["archive_sha256"]
    assert value["checks"] == {"lint": "PASS", "unit": "PASS", "documentation": "PASS", "dev_smoke": "PASS"}
    assert value["critical_files"] and all(SHA.fullmatch(v) for v in value["critical_files"].values())
    smoke = directory / "dev-smoke.json"
    assert digest(smoke) == value["dev_smoke_sha256"]
    proof = json.loads(smoke.read_text())
    assert proof["status"] == "PASS" and proof["image_id"] == value["image_id"]
    assert proof["real_postgresql"] and proof["mcp_tools"] == 9 and not proof["private_data_used"]
    assert proof["inference_executed"] is False
    acceptance = directory / "release-gates.json"
    assert digest(acceptance) == value["local_acceptance_sha256"]
    gate = json.loads(acceptance.read_text())
    assert gate["api_version"] == "pdkp/release-gates/v1" and type(gate["stable_release_approved"]) is bool
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "verify", "release"])
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--commit")
    parser.add_argument("--image-id")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--tag")
    args = parser.parse_args()
    if args.action == "create":
        assert args.commit and COMMIT.fullmatch(args.commit)
        assert args.image_id and re.fullmatch(r"sha256:[a-f0-9]{64}", args.image_id)
        assert args.run_id and args.run_id > 0
        archive = args.directory / ARCHIVE
        version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
        value = {
            "api_version": "pdkp/candidate/v1",
            "repository": REPOSITORY,
            "ci_run_id": args.run_id,
            "commit": args.commit,
            "version": version,
            "image_id": args.image_id,
            "image_archive": ARCHIVE,
            "archive_sha256": digest(archive),
            "archive_bytes": archive.stat().st_size,
            "critical_files": critical_files(),
            "dev_smoke_sha256": digest(args.directory / "dev-smoke.json"),
            "checks": {"lint": "PASS", "unit": "PASS", "documentation": "PASS", "dev_smoke": "PASS"},
            "local_acceptance_sha256": digest(Path("validation/release-gates.json")),
        }
        (args.directory / "release-gates.json").write_bytes(
            Path("validation/release-gates.json").read_bytes()
        )
        (args.directory / "candidate.json").write_text(json.dumps(value, indent=2) + "\n")
    value = verify(args.directory)
    if args.action == "release":
        assert args.tag and TAG.fullmatch(args.tag) and TAG.fullmatch(args.tag)[1] == value["version"]
        gate = json.loads((args.directory / "release-gates.json").read_text())
        assert "-rc." in args.tag or gate["stable_release_approved"], (
            "Local acceptance blocks a stable release"
        )
        notes = (
            f"# {args.tag}\n\nCommit `{value['commit']}`.\n\n"
            f"Imagem única testada em dev: `{value['image_id']}`.\n\n"
            f"SHA256 do arquivo: `{value['archive_sha256']}`.\n\n"
            "CI: lint, testes unitários, documentação e smoke sintético com PostgreSQL e MCP reais. "
            "Documentos privados e inferência GPU não são executados no GitHub. "
            "A promoção local exige plano, artefacto idêntico e backup verificado. "
            "Consultar CHANGELOG.md e E2E_VALIDATION_REPORT.md para limites e provas locais.\n"
        )
        (args.directory / "release-notes.md").write_text(notes)
    print(
        json.dumps(
            {
                "status": "VERIFIED",
                "commit": value["commit"],
                "image_id": value["image_id"],
                "private_data_used": False,
            }
        )
    )


if __name__ == "__main__":
    main()
