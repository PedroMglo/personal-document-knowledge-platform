"""New native callback boundary: recovery must never race a live capture."""

import json
from types import SimpleNamespace

import pytest

from scripts import daily_production_backup as callback
from scripts import run_daily_backup as coordinator


def journal(tmp_path, monkeypatch):
    monkeypatch.setattr(coordinator, "DIRECTORY", tmp_path)
    monkeypatch.setattr(coordinator, "JOURNAL", tmp_path / "journal.json")
    monkeypatch.setattr(coordinator, "ACTIVE_NATIVE", None)
    (tmp_path / "operation").mkdir()
    return {"owner": "test", "directory": "operation", "native_protocol": "pif-coordinated-backup/1",
            "pif_run_attempted": True, "reconciler_restart_required": False}


def test_unresolved_native_group_blocks_own_service_recovery(tmp_path, monkeypatch):
    value = journal(tmp_path, monkeypatch)
    monkeypatch.setattr(coordinator, "native", lambda *a: {"pif_resumed": False, "phase": "RECOVERY_REQUIRED"})
    monkeypatch.setattr(coordinator, "execute", lambda *a, **k: pytest.fail("Do not start own services"))
    with pytest.raises(AssertionError, match="owner recovery"):
        coordinator.recover(value, {})


def test_live_native_process_blocks_recovery_before_any_native_call(tmp_path, monkeypatch):
    value = journal(tmp_path, monkeypatch)
    monkeypatch.setattr(coordinator, "ACTIVE_NATIVE", SimpleNamespace(poll=lambda: None))
    monkeypatch.setattr(coordinator, "native", lambda *a: pytest.fail("Do not race the running hook"))
    with pytest.raises(RuntimeError, match="still running"):
        coordinator.recover(value, {})


def test_failed_callback_can_resume_services_without_replaying_capture(tmp_path, monkeypatch):
    value = journal(tmp_path, monkeypatch)
    actions, calls = [], []

    def native(action, *args):
        actions.append(action)
        return {"pif_resumed": True, "phase": "RESUMED", "status": "FAILED"}

    monkeypatch.setattr(coordinator, "native", native)
    monkeypatch.setattr(coordinator, "execute", lambda args, *a, **k: calls.append(args))
    monkeypatch.setattr(callback, "wait_readiness", lambda: None)
    coordinator.recover(value, {})
    assert actions == ["recover"]
    assert calls[0][-1] == "--recover-latest"
    assert value["recovery_complete"] and value["native_backup_status"] == "FAILED"


def test_older_successful_backup_cannot_prove_the_new_callback(tmp_path, monkeypatch):
    value = journal(tmp_path, monkeypatch)
    backups = tmp_path / "backups"
    operation = backups / "old"
    operation.mkdir(parents=True)
    monkeypatch.setattr(callback, "BACKUPS", backups)
    (backups / "latest.private.json").write_text(json.dumps({"directory": str(operation)}))
    (operation / "maintenance.private.json").write_text(json.dumps({"checkpoint_sha256": "old", "status": "PASS"}))
    result = {"checkpoint": {"path": "/official/new", "sha256": "new"}, "pif_resumed": True,
              "phase": "RESUMED", "status": "SUCCEEDED", "callback_status": "SUCCEEDED"}
    with pytest.raises(AssertionError, match="older callback"):
        coordinator.callback_proof(value, result)


def test_callback_ipc_environment_does_not_inherit_control_credentials(monkeypatch):
    monkeypatch.setenv("PIF_CONTROL_DSN", "synthetic-never-forward")
    monkeypatch.setenv("PGPASSWORD", "synthetic-never-forward")
    environment = callback.systemd_environment()
    assert set(environment) == {"PATH", "LANG", "LC_ALL", "PYTHONDONTWRITEBYTECODE",
                                "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"}
    assert "synthetic-never-forward" not in str(environment)


@pytest.mark.parametrize("code,result", [
    (2, {"api_version": "pif/coordinated-backup/v1", "owner": "test", "status": "DEGRADED"}),
    (1, {"status": "FAILED", "code": "coordinated_backup_failed"}),
])
def test_native_uses_producer_cwd_and_handles_degraded_or_pre_admission_error(tmp_path, monkeypatch, code, result):
    value = journal(tmp_path, monkeypatch)
    seen = []

    def popen(args, **kwargs):
        seen.append((args, kwargs))
        return SimpleNamespace(returncode=code, poll=lambda: code,
                               communicate=lambda **kw: (json.dumps(result).encode(), b""))

    monkeypatch.setattr(coordinator.subprocess, "Popen", popen)
    if "owner" in result:
        assert coordinator.native("recover", value, {})["status"] == "DEGRADED"
    else:
        with pytest.raises(RuntimeError, match="pre-admission"):
            coordinator.native("recover", value, {})
    assert len(seen) == 1 and seen[0][1]["cwd"] == coordinator.contract.PIF
    assert all(not key.startswith(("PIF_", "PG")) for key in seen[0][1]["env"])


def test_long_drain_has_separate_outer_budget_and_does_not_signal_a_running_job(tmp_path, monkeypatch):
    value = journal(tmp_path, monkeypatch)
    result = {"api_version": "pif/coordinated-backup/v1", "owner": "test", "status": "SUCCEEDED"}
    seen = {}

    def communicate(**kwargs):
        seen["wait"] = kwargs["timeout"]
        return json.dumps(result).encode(), b""

    def popen(args, **kwargs):
        seen["arguments"] = args
        return SimpleNamespace(returncode=0, poll=lambda: 0, communicate=communicate,
                               send_signal=lambda *_: pytest.fail("No early signal while within budget"))

    monkeypatch.setattr(coordinator.subprocess, "Popen", popen)
    coordinator.native("run", value, {"callback_ref": "knowledge.daily@1",
                       "drain_timeout_seconds": 14400, "native_timeout_seconds": 21600})
    assert seen["arguments"][-2:] == ["--drain-timeout", "14400"]
    assert seen["wait"] == 21600 and coordinator.ACTIVE_NATIVE is None


@pytest.mark.parametrize("state,accepted", [("active", True), ("activating", False), ("failed", False)])
def test_preflight_refuses_unready_pif_without_drain_or_consumer_service_commands(tmp_path, monkeypatch, state, accepted):
    calls = []
    proof = {"protocol_version": "pif/maintenance/v1", "services": {
        "pif-api.service": "active", "pif-worker.service": state, "pif-tailnet.service": "active"},
        "pending_runs": 1, "running_sql": 1}

    def run(arguments, **kwargs):
        calls.append(arguments)
        assert kwargs["cwd"] == coordinator.contract.PIF
        return SimpleNamespace(returncode=0, stdout=json.dumps(proof).encode(), stderr=b"")

    monkeypatch.setattr(coordinator.subprocess, "run", run)
    if accepted:
        # Jobs are drained by the owner hook; the observer must not cancel them.
        coordinator.native_preflight(tmp_path)
    else:
        with pytest.raises(RuntimeError, match="was not stopped"):
            coordinator.native_preflight(tmp_path)
    assert len(calls) == 1 and calls[0][-1] == "status"


@pytest.mark.parametrize("callback_pid,same_owner", [(None, False), (12345, False), (None, True)])
def test_unstarted_recovery_requires_no_callback_and_a_different_resumed_lease(tmp_path, monkeypatch, callback_pid, same_owner):
    value = journal(tmp_path, monkeypatch)
    value["callback_ref"] = "knowledge.daily@1"
    monkeypatch.setattr(coordinator.contract, "PIF_STATE", tmp_path)
    native_path = tmp_path / "coordinated-backups/test.json"
    native_path.parent.mkdir()
    proof = {"owner": "test", "callback_ref": "knowledge.daily@1", "phase": "RECOVERY_REQUIRED",
             "callback_status": "NOT_STARTED", "checkpoint": None, "pif_resumed": False,
             "code": "unexpected_service_state"}
    native_path.write_text(json.dumps({**proof, **({"callback_pid": callback_pid} if callback_pid else {})}))
    native_path.chmod(0o600)
    session = tmp_path / "maintenance-session.json"
    session.write_text(json.dumps({"owner": "test" if same_owner else "previous", "phase": "RESUMED"}))
    session.chmod(0o600)
    monkeypatch.setattr(coordinator, "native_preflight", lambda *_: {"pending_runs": 0, "running_sql": 0})
    before = native_path.read_bytes(), session.read_bytes()
    if callback_pid or same_owner:
        with pytest.raises(AssertionError):
            coordinator.recover_unstarted(value, proof)
    else:
        assert coordinator.recover_unstarted(value, proof)
        assert value["status"] == "FAILED_BEFORE_CAPTURE" and not value.get("pif_resumed")
    assert before == (native_path.read_bytes(), session.read_bytes())


def test_preflight_failure_supersedes_old_pass_without_stopping_any_writer(tmp_path, monkeypatch):
    from scripts import production_status

    plan = tmp_path/'plan.json'
    plan.write_text(json.dumps({'native_protocol':'pif-coordinated-backup/1','callback_ref':'knowledge.daily@1'}))
    plan.chmod(0o600)
    pointer = tmp_path/'journal.json'
    pointer.write_text(json.dumps({'status':'PASS','recovery_complete':True}))
    monkeypatch.setattr(coordinator,'PLAN',plan)
    monkeypatch.setattr(coordinator,'JOURNAL',pointer)
    monkeypatch.setattr(coordinator,'DIRECTORY',tmp_path)
    monkeypatch.setattr(coordinator.contract,'validate',lambda *a,**k: None)
    monkeypatch.setattr(callback,'database_plan',lambda: None)
    monkeypatch.setattr(callback,'key_bytes',lambda *a: None)
    monkeypatch.setattr(coordinator.sys,'argv',['backup','--run'])
    monkeypatch.setattr(coordinator,'execute',lambda *a,**k: pytest.fail('No writer command before readiness'))

    def unavailable(*args):
        raise RuntimeError('Synthetic unready PIF')

    monkeypatch.setattr(coordinator,'native_preflight',unavailable)
    with pytest.raises(RuntimeError,match='unready'):
        coordinator.main()
    value=json.loads(pointer.read_text())
    assert value['status']=='PREFLIGHT_FAILED' and value['recovery_complete']
    assert not value['pif_run_attempted'] and not value['reconciler_restart_required']
    # The status reader uses a fixed journal basename in production.
    (tmp_path/'maintenance-operation.private.json').write_text(pointer.read_text())
    monkeypatch.setattr(production_status,'DIRECTORY',tmp_path)
    assert production_status.coordinator_status()['ready'] is False
