"""Recovery must never revive a replaced deployment or skip later restarts."""

import json
from types import SimpleNamespace

import pytest

from scripts import daily_production_backup as backup


def prepared(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "BACKUPS", tmp_path)
    operation = tmp_path / "20261104T010000000000Z"
    operation.mkdir()
    journal = {"restart_required": True, "originally_running": backup.RUNNING,
               "images": {name: "sha256:reviewed" for name in backup.RUNNING}}
    path = operation / "maintenance.private.json"
    backup.durable_json(path, journal)
    backup.durable_json(tmp_path / "latest.private.json", {"directory": str(operation)})
    return path


def test_replaced_image_is_never_started(tmp_path, monkeypatch):
    path = prepared(tmp_path, monkeypatch)
    calls = []

    def run(arguments, **kwargs):
        calls.append(arguments)
        return SimpleNamespace(returncode=0, stdout=b"sha256:other\n")

    monkeypatch.setattr(backup.subprocess, "run", run)
    with pytest.raises(AssertionError):
        backup.recover_latest()
    assert all(arguments[1] == "inspect" for arguments in calls)
    assert json.loads(path.read_text())["restart_required"] is True


def test_one_restart_failure_does_not_skip_other_services(tmp_path, monkeypatch):
    path = prepared(tmp_path, monkeypatch)
    starts = []

    def run(arguments, **kwargs):
        if arguments[1] == "inspect":
            return SimpleNamespace(returncode=0, stdout=b"sha256:reviewed\n")
        starts.append(arguments[-1])
        return SimpleNamespace(returncode=int(arguments[-1] == backup.RUNNING[0]), stdout=b"")

    monkeypatch.setattr(backup.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        backup.recover_latest()
    assert starts == backup.RUNNING
    result = json.loads(path.read_text())
    assert result["restart_required"] is True and result["restart_errors"] == [backup.RUNNING[0]]


def test_success_requires_readiness_and_never_operates_pif(tmp_path, monkeypatch):
    path = prepared(tmp_path, monkeypatch)
    calls, health = [], []

    def run(arguments, **kwargs):
        calls.append(arguments)
        return SimpleNamespace(returncode=0, stdout=b"sha256:reviewed\n")

    monkeypatch.setattr(backup.subprocess, "run", run)
    monkeypatch.setattr(backup, "wait_readiness", lambda: health.append(True))
    backup.recover_latest()
    assert health == [True]
    assert all(arguments[0] == "docker" for arguments in calls)
    assert json.loads(path.read_text())["restart_required"] is False


def test_failed_readiness_keeps_recovery_pending(tmp_path, monkeypatch):
    path = prepared(tmp_path, monkeypatch)
    monkeypatch.setattr(backup.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=b"sha256:reviewed\n"))

    def unavailable():
        raise RuntimeError("Unhealthy")

    monkeypatch.setattr(backup, "wait_readiness", unavailable)
    with pytest.raises(RuntimeError):
        backup.recover_latest()
    assert json.loads(path.read_text())["restart_required"] is True
