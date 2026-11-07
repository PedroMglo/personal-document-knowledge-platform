import json

import pytest

from scripts import ci_candidate, promote_application


def candidate(tmp_path):
    image = "sha256:" + "a" * 64
    archive = tmp_path / "knowledge-image.tar.gz"
    archive.write_bytes(b"synthetic-archive-for-metadata-tests")
    smoke = {
        "status": "PASS",
        "image_id": image,
        "real_postgresql": True,
        "mcp_tools": 9,
        "private_data_used": False,
        "inference_executed": False,
    }
    (tmp_path / "dev-smoke.json").write_text(json.dumps(smoke))
    (tmp_path / "release-gates.json").write_text(
        json.dumps({"api_version": "pdkp/release-gates/v1", "stable_release_approved": False})
    )
    value = {
        "api_version": "pdkp/candidate/v1",
        "repository": ci_candidate.REPOSITORY,
        "ci_run_id": 123,
        "commit": "b" * 40,
        "version": "0.3.0",
        "image_id": image,
        "image_archive": ci_candidate.ARCHIVE,
        "archive_bytes": archive.stat().st_size,
        "archive_sha256": ci_candidate.digest(archive),
        "critical_files": {"db/control/001.sql": "c" * 64},
        "dev_smoke_sha256": ci_candidate.digest(tmp_path / "dev-smoke.json"),
        "local_acceptance_sha256": ci_candidate.digest(tmp_path / "release-gates.json"),
        "checks": {"lint": "PASS", "unit": "PASS", "documentation": "PASS", "dev_smoke": "PASS"},
    }
    (tmp_path / "candidate.json").write_text(json.dumps(value))
    return value


@pytest.mark.parametrize("change", ["archive", "dev-proof", "gate", "path", "repository", "failed-check"])
def test_altered_candidate_or_untrusted_origin_cannot_be_promoted(tmp_path, change):
    value = candidate(tmp_path)
    assert ci_candidate.verify(tmp_path) == value
    if change == "archive":
        (tmp_path / "knowledge-image.tar.gz").write_bytes(b"altered")
    elif change == "dev-proof":
        (tmp_path / "dev-smoke.json").write_text("{}")
    elif change == "gate":
        (tmp_path / "release-gates.json").write_text('{"stable_release_approved":true}')
    else:
        if change == "path":
            value["image_archive"] = "../outside.tar.gz"
        if change == "repository":
            value["repository"] = "untrusted/project"
        if change == "failed-check":
            value["checks"]["unit"] = "FAIL"
        (tmp_path / "candidate.json").write_text(json.dumps(value))
    with pytest.raises(AssertionError):
        ci_candidate.verify(tmp_path)


def test_missing_local_acceptance_blocks_production_before_any_docker_operation(tmp_path, monkeypatch):
    candidate(tmp_path)
    monkeypatch.setattr(
        promote_application, "command", lambda *a, **k: pytest.fail("No service or network operation")
    )
    monkeypatch.setattr(
        promote_application, "inspect_images", lambda *a: pytest.fail("No service inspection")
    )
    with pytest.raises(AssertionError, match="acceptance"):
        promote_application.plan(tmp_path, "v0.3.0")


def test_image_change_preserves_other_environment_bytes_and_refuses_ambiguous_key():
    body = b"SYNTHETIC_SECRET=preserve-me\nKNOWLEDGE_IMAGE=sha256:old\nOTHER=value\n"
    updated = promote_application.replace_image(body, "sha256:" + "d" * 64)
    assert updated.replace(("sha256:" + "d" * 64).encode(), b"sha256:old") == body
    with pytest.raises(AssertionError):
        promote_application.replace_image(body + b"KNOWLEDGE_IMAGE=second\n", "sha256:" + "d" * 64)


def test_atomic_environment_replace_remains_private(tmp_path, monkeypatch):
    target = tmp_path / "runtime.env"
    target.write_bytes(b"old")
    monkeypatch.setattr(promote_application, "ENVIRONMENT", target)
    promote_application.write_environment(b"new-complete-content")
    assert target.read_bytes() == b"new-complete-content" and target.stat().st_mode & 0o077 == 0
    assert list(tmp_path.iterdir()) == [target]
