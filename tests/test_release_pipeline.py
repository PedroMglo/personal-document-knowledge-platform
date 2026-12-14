import json

import pytest

from scripts import ci_candidate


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


def test_new_releases_require_native_smoke_tied_to_the_exact_commit(tmp_path):
    value = candidate(tmp_path)
    with pytest.raises(AssertionError, match="validated Airflow"):
        ci_candidate.verify(tmp_path, require_airflow=True)

    value["api_version"] = ci_candidate.AIRFLOW_CANDIDATE
    proof_path = tmp_path / "dev-smoke.json"
    proof = json.loads(proof_path.read_text()) | {"revision": value["commit"]}
    proof.update({check: True for check in ci_candidate.AIRFLOW_SMOKE_CHECKS})
    manifest_path = tmp_path / "candidate.json"

    def save():
        proof_path.write_text(json.dumps(proof))
        manifest_path.write_text(json.dumps(value | {"dev_smoke_sha256": ci_candidate.digest(proof_path)}))

    save()
    assert ci_candidate.verify(tmp_path, require_airflow=True)["api_version"] == ci_candidate.AIRFLOW_CANDIDATE
    proof["native_source_read"] = False
    save()
    with pytest.raises(AssertionError, match="Missing Airflow application proof"):
        ci_candidate.verify(tmp_path, require_airflow=True)
    proof["native_source_read"] = True
    proof["revision"] = "c" * 40
    save()
    with pytest.raises(AssertionError, match="Image revision"):
        ci_candidate.verify(tmp_path, require_airflow=True)


@pytest.mark.parametrize(
    "change", ["missing", "digest", "revision", "application_image_id", "image_id", "private_data_used", "inference_executed"]
)
def test_paired_candidate_requires_inference_proof_for_both_exact_images(tmp_path, change):
    value = candidate(tmp_path)
    historical_assets = ci_candidate.release_assets(value)
    app_path = tmp_path / "dev-smoke.json"
    proof = json.loads(app_path.read_text()) | {"revision": value["commit"]}
    proof.update({check: True for check in ci_candidate.AIRFLOW_SMOKE_CHECKS})
    app_path.write_text(json.dumps(proof))
    value.update(api_version=ci_candidate.PAIRED_CANDIDATE, dev_smoke_sha256=ci_candidate.digest(app_path),
                 inference_image_id="sha256:" + "d" * 64)
    inference = {
        "status": "PASS",
        "revision": value["commit"],
        "image_id": value["inference_image_id"],
        "application_image_id": value["image_id"],
        "no_pif_runtime": True,
        "dependency_lock_matches": True,
        "offline_image": True,
        "private_data_used": False,
        "inference_executed": False,
    }
    inference_path = tmp_path / ci_candidate.INFERENCE_SMOKE
    manifest = tmp_path / "candidate.json"

    def save():
        inference_path.write_text(json.dumps(inference))
        value["inference_smoke_sha256"] = ci_candidate.digest(inference_path)
        manifest.write_text(json.dumps(value))

    save()
    assert ci_candidate.verify(tmp_path, require_airflow=True) == value
    assert ci_candidate.release_assets(value) == historical_assets + [ci_candidate.INFERENCE_SMOKE]
    if change == "missing":
        inference_path.unlink()
    elif change == "digest":
        inference_path.write_text("{}")
    else:
        inference[change] = True if type(inference[change]) is bool else "e" * len(inference[change])
        save()
    with pytest.raises(AssertionError):
        ci_candidate.verify(tmp_path, require_airflow=True)
