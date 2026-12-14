"""Build-once release metadata. No documents, credentials or production I/O."""

import argparse
import hashlib
import json
import re
import tomllib
from pathlib import Path

from scripts.package_candidate import source_files

REPOSITORY = "PedroMglo/personal-document-knowledge-platform"
ARCHIVE = "knowledge-image.tar.gz"
SHA = re.compile(r"^[a-f0-9]{64}$")
COMMIT = re.compile(r"^[a-f0-9]{40}$")
TAG = re.compile(r"^v([0-9]+\.[0-9]+\.[0-9]+)(?:-rc\.[1-9][0-9]*)?$")
AIRFLOW_CANDIDATE = "pdkp/candidate/v2"
PAIRED_CANDIDATE = "pdkp/candidate/v3"
INFERENCE_SMOKE = "inference-smoke.json"
AIRFLOW_SMOKE_CHECKS = ("airflow_status", "native_source_read", "legacy_source_hidden", "source_revocation",
                        "cross_domain_denied", "no_pif_runtime")


def digest(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def critical_files():
    files = sorted(
        path for path in source_files() if path.parts[0] in {"airflow", "db", "contracts"}
    )
    files.extend(Path("deploy") / name for name in (
        "Containerfile.knowledge-airflow", "Containerfile.knowledge-airflow.dockerignore",
        "compose.knowledge-airflow.yaml", "requirements.knowledge-airflow.txt",
        "Containerfile.inference-airflow", "Containerfile.inference-airflow.dockerignore",
        "compose.inference.yaml", "compose.inference-airflow.yaml",
    ))
    return {str(p): digest(p) for p in sorted(files)}


def release_assets(candidate):
    assets = ["candidate.json", "dev-smoke.json", "release-gates.json", ARCHIVE]
    if candidate["api_version"] == PAIRED_CANDIDATE:
        assets.append(INFERENCE_SMOKE)
    return assets


def verify(directory, *, require_airflow=False):
    if not __debug__:
        raise RuntimeError("Candidate verification requires Python assertions")
    directory = Path(directory)
    path = directory / "candidate.json"
    value = json.loads(path.read_text())
    required = {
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
    native = (AIRFLOW_CANDIDATE, PAIRED_CANDIDATE)
    assert value["api_version"] in ("pdkp/candidate/v1", *native) and value["repository"] == REPOSITORY
    if value["api_version"] == PAIRED_CANDIDATE:
        required.update({"inference_image_id", "inference_smoke_sha256"})
    assert set(value) == required
    if require_airflow:
        assert value["api_version"] in native, "New releases require a validated Airflow application image"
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
    if value["api_version"] in native:
        assert proof.get("revision") == value["commit"], "Image revision must match the candidate commit"
        assert all(proof.get(check) is True for check in AIRFLOW_SMOKE_CHECKS), "Missing Airflow application proof"
    if value["api_version"] == PAIRED_CANDIDATE:
        assert re.fullmatch(r"sha256:[a-f0-9]{64}", value["inference_image_id"])
        assert value["inference_image_id"] != value["image_id"]
        inference = directory / INFERENCE_SMOKE
        assert inference.is_file() and not inference.is_symlink() and digest(inference) == value["inference_smoke_sha256"]
        inference_proof = json.loads(inference.read_text())
        assert (inference_proof["status"], inference_proof["revision"], inference_proof["application_image_id"],
                inference_proof["image_id"]) == ("PASS", value["commit"], value["image_id"], value["inference_image_id"])
        assert all(inference_proof[key] is True for key in ("dependency_lock_matches", "offline_image", "no_pif_runtime"))
        assert inference_proof["private_data_used"] is False and inference_proof["inference_executed"] is False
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
    parser.add_argument("--inference-image-id")
    parser.add_argument("--run-id", type=int)
    parser.add_argument("--tag")
    args = parser.parse_args()
    if args.action == "create":
        assert args.commit and COMMIT.fullmatch(args.commit)
        assert args.image_id and re.fullmatch(r"sha256:[a-f0-9]{64}", args.image_id)
        assert args.inference_image_id and re.fullmatch(r"sha256:[a-f0-9]{64}", args.inference_image_id)
        assert args.run_id and args.run_id > 0
        archive = args.directory / ARCHIVE
        version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
        value = {
            "api_version": PAIRED_CANDIDATE,
            "repository": REPOSITORY,
            "ci_run_id": args.run_id,
            "commit": args.commit,
            "version": version,
            "image_id": args.image_id,
            "inference_image_id": args.inference_image_id,
            "inference_smoke_sha256": digest(args.directory / INFERENCE_SMOKE),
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
    value = verify(args.directory, require_airflow=args.action in {"create", "release"})
    if args.action == "release":
        assert args.tag and TAG.fullmatch(args.tag) and TAG.fullmatch(args.tag)[1] == value["version"]
        gate = json.loads((args.directory / "release-gates.json").read_text())
        assert "-rc." in args.tag or gate["stable_release_approved"], (
            "Local acceptance blocks a stable release"
        )
        inference = value.get("inference_image_id")
        inference_note = f"Imagem de inferência testada em CI: `{inference}`.\n\n" if inference else ""
        notes = (
            f"# {args.tag}\n\nCommit `{value['commit']}`.\n\n"
            f"Imagem da API e MCP testada em dev: `{value['image_id']}`.\n\n"
            f"{inference_note}"
            f"SHA256 do arquivo: `{value['archive_sha256']}`.\n\n"
            "CI com lint, testes unitários, documentação e ensaio sintético Airflow com PostgreSQL, REST e MCP. "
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
                **({"inference_image_id": value["inference_image_id"]} if "inference_image_id" in value else {}),
                "private_data_used": False,
            }
        )
    )


if __name__ == "__main__":
    main()
