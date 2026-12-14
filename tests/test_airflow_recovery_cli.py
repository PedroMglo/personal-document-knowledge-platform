import json
import sys
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

from knowledge.airflow_backup_cycle import backup_journal_lock
from scripts import airflow_recovery
from scripts.airflow_recovery import check_airflow_maintenance


def test_maintenance_check_is_scoped_and_does_not_export_backup_credentials(tmp_path, monkeypatch):
    script = tmp_path / "scripts" / "project_maintenance.py"
    script.parent.mkdir()
    script.touch()
    release = "a" * 40
    settings = {"environment": "prd", "operation_id": "b" * 32,
                "manager_checkout": str(tmp_path), "manager_python": "/fixture/python"}
    expected = {"project_id": "pdkp", "environment": "prd", "release": release,
                "operation_id": "b" * 32, "window_id": "c" * 32}
    monkeypatch.setenv("PDKP_FIXTURE_BACKUP_DSN", "synthetic-secret")
    response = CompletedProcess([], 0, stdout=json.dumps(expected | {"phase": "held"}))
    with patch("scripts.airflow_recovery.subprocess.run", return_value=response) as run:
        assert check_airflow_maintenance(settings, release) == expected
    assert "PDKP_FIXTURE_BACKUP_DSN" not in run.call_args.kwargs["env"]
    assert run.call_args.args[0][-6:] == [
        "--environment", "prd", "--release", release, "--operation-id", "b" * 32,
    ]

    for fields in ({"environment": "dev"}, {"phase": "opening"}, {"window_id": None}):
        response.stdout = json.dumps(expected | {"phase": "held"} | fields)
        with (patch("scripts.airflow_recovery.subprocess.run", return_value=response),
              pytest.raises(ValueError, match="different scope")):
            check_airflow_maintenance(settings, release)


def test_copy_receipt_records_the_digest_verified_on_the_mounted_filesystem(tmp_path, monkeypatch, capsys):
    digest = "d" * 64
    source = tmp_path / "pdkp-20261214T031500123456Z.enc"
    mount = tmp_path / "external"
    copy = mount / "pdkp" / source.name
    journal = tmp_path / "journal.json"
    saved_capture = {"released": True, "archive": {"name": source.name, "sha256": digest}}
    journal.write_text(json.dumps(saved_capture))
    monkeypatch.setattr(sys, "argv", ["recovery", "copy-cycle", str(journal), str(tmp_path),
                                    str(mount), "--filesystem-uuid", "test-filesystem"])

    def verified_copy(archive, target, *, expected_sha256, **kwargs):
        assert archive == source and target == mount
        assert expected_sha256 == digest
        with pytest.raises(BlockingIOError):
            with backup_journal_lock(journal):
                pytest.fail("A new capture must wait for the copy receipt")
        return copy  # The mount may no longer be reachable when the receipt is printed.

    monkeypatch.setattr(airflow_recovery, "copy_to_mount", verified_copy)
    airflow_recovery.main()
    receipt = {"status": "COPY_VERIFIED", "archive": copy.name,
               "sha256": digest, "filesystem_uuid": "test-filesystem"}
    assert json.loads(capsys.readouterr().out) == receipt
    assert json.loads(journal.read_text()) == saved_capture | {"independent_copy": receipt}


def test_restore_receipt_records_the_archive_release_and_environment(tmp_path, monkeypatch, capsys):
    archive = tmp_path / "external" / "copied.enc"
    release, digest, cluster = "a" * 40, "b" * 64, "1234"
    monkeypatch.setenv("RECOVERY_FIXTURE_DSN", "synthetic-dsn")
    monkeypatch.setattr(sys, "argv", ["recovery", "restore", str(archive), str(tmp_path / "restore"),
                                    "--key", str(tmp_path / "key"), "--admin-dsn-env", "RECOVERY_FIXTURE_DSN",
                                    "--release", release, "--target-cluster", cluster,
                                    "--expected-sha256", digest, "--environment", "prd"])

    def verified_restore(input_archive, key, destination, dsn, **kwargs):
        assert input_archive == archive
        assert kwargs == {"release": release, "target_cluster": cluster,
                          "expected_sha256": digest, "environment": "prd"}
        return ["fixture"]

    monkeypatch.setattr(airflow_recovery, "restore", verified_restore)
    airflow_recovery.main()
    output = capsys.readouterr().out
    assert json.loads(output) == {"status": "DATABASES_RESTORED", "databases": ["fixture"], "release": release,
                                  "target_cluster": cluster, "archive": archive.name, "sha256": digest,
                                  "environment": "prd"}
