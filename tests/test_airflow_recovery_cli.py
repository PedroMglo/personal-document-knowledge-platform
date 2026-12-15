import json
import sys
from subprocess import CompletedProcess
from types import SimpleNamespace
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


def test_copy_cycle_keeps_progress_when_an_older_copy_must_retry(tmp_path, monkeypatch):
    journal = tmp_path / "journal.json"
    latest, older, remaining = (
        {"name": f"pdkp-202612{day}T031500123456Z.enc", "sha256": digest * 64}
        for day, digest in ((14, "a"), (12, "b"), (13, "c"))
    )
    capture = {"released": True, "archive": latest}
    journal.write_text(json.dumps(capture | {"pending_copies": [older, remaining]}))
    args = SimpleNamespace(journal=journal, output=tmp_path, mount=tmp_path / "external",
                           filesystem_uuid="fixture", project_directory="pdkp")
    calls = []

    def copy(archive, mount, *, expected_sha256, **kwargs):
        calls.append((archive.name, expected_sha256))
        if archive.name == remaining["name"] and len(calls) == 3:
            raise OSError("Destination became unavailable")
        return mount / kwargs["project_directory"] / archive.name

    monkeypatch.setattr(airflow_recovery, "copy_to_mount", copy)
    with pytest.raises(OSError, match="unavailable"):
        airflow_recovery.copy_completed_cycle(args)
    assert calls == [(item["name"], item["sha256"]) for item in (latest, older, remaining)]
    record = json.loads(journal.read_text())
    assert record["independent_copy"]["archive"] == latest["name"]
    assert record["pending_copies"] == [remaining]

    result = airflow_recovery.copy_completed_cycle(args)
    assert calls[3:] == [(item["name"], item["sha256"]) for item in (latest, remaining)]
    assert result == record["independent_copy"] | {"recovered_pending_copies": 1}
    assert json.loads(journal.read_text()) == capture | {"independent_copy": record["independent_copy"]}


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
