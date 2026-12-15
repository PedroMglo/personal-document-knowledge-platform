import json
from datetime import UTC, datetime, timedelta

import pytest

from scripts import production_status as status

RELEASE = "a" * 40
NOW = datetime(2026, 12, 14, 8, tzinfo=UTC)
ARCHIVE = "pdkp-20261214T031500123456Z.enc"
DIGEST = "b" * 64


@pytest.mark.parametrize(("changes", "daily"), [
    ({}, "PASS"),
    ({"released": False}, "RECOVERY_PENDING"),
    ({"environment": "dev"}, "DEPLOYMENT_SCOPE_MISMATCH"),
    ({"release": "c" * 40}, "DEPLOYMENT_SCOPE_MISMATCH"),
    ({"independent_copy": {"status": "COPY_VERIFIED", "archive": ARCHIVE, "sha256": "d" * 64}}, "COPY_PENDING"),
    ({"independent_copy": {}}, "COPY_PENDING"),
])
def test_backup_status_only_accepts_a_copy_of_the_current_production_capture(tmp_path, changes, daily):
    journal = tmp_path / "backup.json"
    capture = {"released": True, "environment": "prd", "release": RELEASE,
               "archive": {"name": ARCHIVE, "sha256": DIGEST},
               "independent_copy": {"status": "COPY_VERIFIED", "archive": ARCHIVE, "sha256": DIGEST,
                                    "filesystem_uuid": "external-fixture"}}
    journal.write_text(json.dumps(capture | changes))
    result = status.backup_status(journal, RELEASE, now=NOW)
    assert result["daily"] == daily
    assert result["ready"] is (daily == "PASS")
    if daily == "PASS":
        later = status.backup_status(journal, RELEASE, now=NOW + timedelta(days=3))
        assert later["daily"] == "CAPTURE_TIME_OUTSIDE_WINDOW" and later["ready"] is False


def test_status_requires_the_deployed_production_bundle_and_all_five_dags(tmp_path):
    receipt = tmp_path / "current.json"
    project = {"id": "pdkp", "commit": RELEASE, "environment": "production", "enabled": True}
    deployment = {"status": "PASS", "projects": [project], "observed_versions": dict.fromkeys(status.DAGS, RELEASE)}
    receipt.write_text(json.dumps(deployment))
    assert status.deployment_status(receipt) == {"ready": True, "release": RELEASE, "dag_ids": list(status.DAGS)}
    for changed in (
        {"projects": [project | {"environment": "development"}]},
        {"observed_versions": {status.DAGS[0]: RELEASE}},
        {"status": "APPLYING"},
    ):
        receipt.write_text(json.dumps(deployment | changed))
        assert status.deployment_status(receipt)["ready"] is False


def test_status_counts_older_pending_copies_after_verifying_the_latest(tmp_path):
    journal = tmp_path / "backup.json"
    journal.write_text(json.dumps({"released": True, "environment": "prd", "release": RELEASE,
                                   "archive": {"name": ARCHIVE, "sha256": DIGEST},
                                   "independent_copy": {"status": "COPY_VERIFIED", "archive": ARCHIVE,
                                                        "sha256": DIGEST, "filesystem_uuid": "fixture"},
                                   "pending_copies": [{"name": ARCHIVE.replace("1214", "1213"), "sha256": DIGEST}]}))
    result = status.backup_status(journal, RELEASE, now=NOW)
    assert result["offsite_verified"] is True
    assert result["pending_independent_copies"] == 1
