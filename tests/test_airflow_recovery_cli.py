import json
from subprocess import CompletedProcess
from unittest.mock import patch

import pytest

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
