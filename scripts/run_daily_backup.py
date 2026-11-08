"""Pause own reconciler and call the official PIF coordinated-backup CLI.

PIF owns lock/lease/drain/checkpoint/callback/resume. No PIF engine, control
credentials, replay or callback execution is implemented by this coordinator.
"""

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

from scripts import daily_production_backup as callback
from scripts import pif_backup_contract as contract
from scripts.daily_production_backup import durable_json, private_file
from scripts.production_databases import DIRECTORY

PLAN = DIRECTORY / "maintenance-plan.private.json"
JOURNAL = DIRECTORY / "maintenance-operation.private.json"
RECONCILER = "pdkp-production-reconciler-1"
ACTIVE_NATIVE = None
STOP_REQUESTED = False


def execute(arguments, directory, name, *, timeout=180, accepted_codes=(0,)):
    result = subprocess.run(arguments, capture_output=True, timeout=timeout)
    durable_json(directory / (name + ".private.json"), {"returncode": result.returncode,
                 "stdout": result.stdout.decode(errors="replace"), "stderr": result.stderr.decode(errors="replace")})
    if result.returncode not in accepted_codes:
        raise RuntimeError("Backup command failed; details stay private")
    return result.stdout


def native_environment():
    return {name: os.environ[name] for name in ["PATH", "HOME", "USER", "LANG", "LC_ALL",
            "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"] if name in os.environ}


def native_preflight(directory):
    """Refuse before stopping our writer when PIF cannot admit maintenance.

    The official hook still owns the final admission/drain under its lock. This
    observation cannot replace its recovery proof or rule out a later race.
    """
    result = subprocess.run([str(contract.PYTHON), str(contract.MAINTENANCE), "status"],
                            cwd=contract.PIF, env=native_environment(),
                            capture_output=True, timeout=60)
    durable_json(directory / "pif-preflight.private.json", {
        "returncode": result.returncode, "stdout": result.stdout.decode(errors="replace"),
        "stderr": result.stderr.decode(errors="replace")})
    proof = json.loads(result.stdout)
    expected = {name: "active" for name in ["pif-api.service", "pif-worker.service", "pif-tailnet.service"]}
    if (result.returncode != 0 or proof.get("protocol_version") != "pif/maintenance/v1"
            or proof.get("services") != expected):
        raise RuntimeError("PIF maintenance unavailable; own reconciler was not stopped")
    return proof


def native(action, journal, plan):
    global ACTIVE_NATIVE
    arguments = [str(contract.PYTHON), str(contract.NATIVE), action, "--owner", journal["owner"]]
    if action == "run":
        arguments += ["--callback-ref", plan["callback_ref"], "--drain-timeout",
                      str(plan["drain_timeout_seconds"])]
    process = subprocess.Popen(arguments, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=native_environment(),
                               cwd=contract.PIF)
    ACTIVE_NATIVE = process
    try:
        stdout, stderr = process.communicate(
            timeout=plan.get("native_timeout_seconds", contract.NATIVE_TIMEOUT_SECONDS))
    except subprocess.TimeoutExpired:
        process.send_signal(signal.SIGTERM)
        try:
            stdout, stderr = process.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            journal["native_process_requires_owner"] = process.pid
            durable_json(JOURNAL, journal)
            raise RuntimeError("Native helper still active; preserve the maintenance journal") from None
    finally:
        if process.poll() is not None:
            ACTIVE_NATIVE = None
    durable_json(DIRECTORY / journal["directory"] / ("pif-" + action + ".private.json"), {
        "returncode": process.returncode, "stdout": stdout.decode(errors="replace"),
        "stderr": stderr.decode(errors="replace")})
    value = json.loads(stdout)
    if "owner" not in value or "api_version" not in value:
        raise RuntimeError("Native hook returned a pre-admission error; inspect the private receipt")
    assert process.returncode in (0, 1, 2) and value["owner"] == journal["owner"]
    assert value["api_version"] == "pif/coordinated-backup/v1"
    return value


def pif_ready():
    with httpx.Client(trust_env=False, timeout=5) as client:
        for _ in range(30):
            try:
                if client.get("https://pif.tailbdd92e.ts.net/health/ready").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
    raise RuntimeError("PIF readiness failed after native resume")


def recover_unstarted(journal, proof):
    """Recover only our writer after a proved PIF pre-quiesce refusal.

    No PIF journal is changed or declared resumed. Any possible callback,
    checkpoint, own maintenance lease or unknown failure stays fail closed.
    """
    if not (proof.get("code") == "unexpected_service_state"
            and proof.get("callback_status") == "NOT_STARTED"
            and proof.get("checkpoint") is None and not proof.get("pif_resumed")):
        return False
    native_path = contract.PIF_STATE / "coordinated-backups" / (journal["owner"] + ".json")
    session_path = contract.PIF_STATE / "maintenance-session.json"
    private_file(native_path)
    private_file(session_path)
    recorded = json.loads(native_path.read_text())
    session = json.loads(session_path.read_text())
    assert recorded["owner"] == proof["owner"] == journal["owner"]
    assert recorded["callback_ref"] == proof["callback_ref"] == journal["callback_ref"]
    assert recorded["phase"] == proof["phase"] == "RECOVERY_REQUIRED"
    assert recorded.get("code") == "unexpected_service_state" and recorded.get("callback_status") == "NOT_STARTED"
    assert not any(recorded.get(key) is not None for key in ["callback_pid", "callback_pgid", "checkpoint", "callback_exit"])
    assert session["owner"] != journal["owner"] and session["phase"] == "RESUMED"
    observed = native_preflight(DIRECTORY / journal["directory"])
    assert observed["pending_runs"] == observed["running_sql"] == 0
    assert json.loads(native_path.read_text()) == recorded and json.loads(session_path.read_text()) == session
    journal.update(native_failed_before_capture=True, pif_stayed_active=True,
                   native_backup_status="FAILED", status="FAILED_BEFORE_CAPTURE")
    durable_json(DIRECTORY / journal["directory"] / "unstarted-recovery-proof.private.json", {
        "native_report": proof, "maintenance_status": observed,
        "different_maintenance_owner_resumed": True, "callback_never_started": True,
        "pif_journals_changed": False, "backup_still_failed": True})
    durable_json(JOURNAL, journal)
    return True


def recover(journal, plan):
    assert journal.get("native_protocol") == "pif-coordinated-backup/1", "Review an unfinished legacy maintenance first"
    if ACTIVE_NATIVE is not None and ACTIVE_NATIVE.poll() is None:
        raise RuntimeError("Do not resume own writers while the native helper is still running")
    directory = DIRECTORY / journal["directory"]
    if journal.get("pif_run_attempted"):
        proof = native("recover", journal, plan)
        if not (proof.get("pif_resumed") and proof["phase"] == "RESUMED"):
            assert recover_unstarted(journal, proof), "Native callback still requires owner recovery"
        else:
            journal["pif_resumed"] = True
            journal["native_backup_status"] = proof["status"]
        durable_json(JOURNAL, journal)
    execute([sys.executable, "-m", "scripts.daily_production_backup", "--recover-latest"], directory, "knowledge-recovery")
    callback.wait_readiness()
    if journal.get("reconciler_restart_required"):
        pif_ready()
        image = execute(["docker", "inspect", "--format", "{{.Image}}", RECONCILER], directory, "reconciler-image").decode().strip()
        assert image == journal["reconciler_image"], "Do not resume a replaced reconciler"
        execute(["docker", "start", RECONCILER], directory, "reconciler-start")
        journal["reconciler_restart_required"] = False
    journal["recovery_complete"] = True
    if journal.get("status") == "RECOVERY_REQUIRED":
        journal["status"] = "FAILED" if journal.get("native_backup_status") == "FAILED" else "RECOVERED_REVIEW_BACKUP_PROOF"
    if "recovery_error" in journal:
        journal["previous_recovery_error"] = journal.pop("recovery_error")
    durable_json(JOURNAL, journal)


def callback_proof(journal, result):
    assert result.get("checkpoint") and result["pif_resumed"] and result["phase"] == "RESUMED"
    checkpoint = result["checkpoint"]
    durable_json(DIRECTORY / journal["directory"] / "checkpoint.private.json", {
        **checkpoint, "owner": journal["owner"]})
    pointer = json.loads((callback.BACKUPS / "latest.private.json").read_text())
    operation = Path(pointer["directory"])
    assert operation.parent == callback.BACKUPS and not operation.is_symlink()
    proof = json.loads((operation / "maintenance.private.json").read_text())
    assert proof["checkpoint_sha256"] == checkpoint["sha256"], "Never adopt an older callback result"
    journal["callback_directory"] = str(operation)
    journal["native_backup_status"] = result["status"]
    if result["status"] == "SUCCEEDED":
        assert result["callback_status"] == "SUCCEEDED" and proof["status"] == "PASS" and proof["offsite_verified"]
        return "PASS"
    if proof["status"] == "DEGRADED_OFFSITE_UNAVAILABLE":
        return proof["status"]
    raise RuntimeError("Native callback failed; preserve proof for operator recovery")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", action="store_true")
    group.add_argument("--recover", action="store_true")
    group.add_argument("--prepare-plan", action="store_true")
    parser.add_argument("--revise", action="store_true")
    parser.add_argument("--callback-ref", default="knowledge.daily@1")
    parser.add_argument("--resume-owner", help="Reuse only the exact owner previously refused before native admission")
    args = parser.parse_args()
    if args.prepare_plan:
        if JOURNAL.exists():
            assert json.loads(JOURNAL.read_text()).get("recovery_complete"), "Recover the preceding session before upgrading"
        plan = contract.prepare(args.callback_ref)
        protocol = subprocess.run([str(contract.PYTHON), str(contract.NATIVE), "--version"], capture_output=True, text=True, timeout=15, check=True)
        assert protocol.stdout.strip() == plan["native_protocol"]
        if PLAN.exists():
            assert args.revise
            previous = PLAN.with_name("maintenance-plan-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".previous.private.json")
            previous.write_bytes(PLAN.read_bytes())
            previous.chmod(0o600)
        durable_json(PLAN, plan)
        print(json.dumps({"status": "PLAN_PREPARED_TRUSTED", "callback_ref": plan["callback_ref"],
                          "manifest_sha256": plan["callback_manifest_sha256"], "entrypoint_sha256": plan["callback_entrypoint_sha256"]}))
        return
    assert not args.revise
    private_file(PLAN)
    plan = json.loads(PLAN.read_text())
    contract.validate(plan, require_trusted=not args.recover)
    lock = (DIRECTORY / "maintenance-coordinator.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if JOURNAL.exists():
        previous = json.loads(JOURNAL.read_text())
        if args.recover:
            if not previous.get("recovery_complete"):
                recover(previous, plan)
            print(json.dumps({"status": "RECOVERY_COMPLETE", "pif_operated_by": "official-coordinated-backup-cli"}))
            return
        assert previous.get("recovery_complete"), "Recover the preceding maintenance session first"
        if args.resume_owner:
            assert args.run and previous["owner"] == args.resume_owner and previous.get("native_failed_before_admission"), "Only the recorded pre-admission owner can be resumed"
    elif args.recover:
        print(json.dumps({"status": "NO_RECOVERY_NEEDED"}))
        return
    else:
        assert not args.resume_owner, "An explicit pre-admission journal is required"
    callback.database_plan()
    callback.key_bytes(DIRECTORY / "backup-key.private")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    relative = "maintenance-" + stamp
    directory = DIRECTORY / relative
    directory.mkdir(mode=0o700)
    if JOURNAL.exists():
        durable_json(directory / "previous-operation.private.json", json.loads(JOURNAL.read_text()))
    try:
        native_preflight(directory)
    except Exception as exc:
        # No writer has been stopped. Preserve the failed attempt as latest so
        # an older recent PASS cannot make production-status report READY.
        durable_json(JOURNAL, {"owner": args.resume_owner or "knowledge_" + stamp,
            "directory": relative, "status": "PREFLIGHT_FAILED", "recovery_complete": True,
            "reconciler_restart_required": False, "pif_run_attempted": False, "pif_resumed": False,
            "native_protocol": plan["native_protocol"], "callback_ref": plan["callback_ref"],
            "error_type": type(exc).__name__})
        raise
    active = execute(["docker", "ps", "--format", "{{.Names}}"], directory, "docker-running").decode().splitlines()
    assert set(callback.RUNNING) <= set(active)
    journal = {"owner": args.resume_owner or "knowledge_" + stamp, "directory": relative, "recovery_complete": False,
               "reconciler_restart_required": RECONCILER in active, "pif_run_attempted": False,
               "pif_resumed": False, "status": "PREPARED", "native_protocol": plan["native_protocol"],
               "callback_ref": plan["callback_ref"]}
    if args.resume_owner:
        journal["resumed_pre_admission_owner"] = True
    if RECONCILER in active:
        journal["reconciler_image"] = execute(["docker", "inspect", "--format", "{{.Image}}", RECONCILER], directory, "reconciler-image-before").decode().strip()
    durable_json(JOURNAL, journal)
    durable_json(directory / "intent.private.json", journal)

    def interrupted(signum, frame):
        global STOP_REQUESTED
        STOP_REQUESTED = True
        if ACTIVE_NATIVE is not None and ACTIVE_NATIVE.poll() is None:
            ACTIVE_NATIVE.send_signal(signal.SIGTERM)

    signal.signal(signal.SIGTERM, interrupted)
    error = None
    try:
        if RECONCILER in active:
            execute(["docker", "stop", "--time", "60", RECONCILER], directory, "reconciler-stop")
        if STOP_REQUESTED:
            raise InterruptedError("Backup cancelled before native admission")
        journal["pif_run_attempted"] = True
        durable_json(JOURNAL, journal)
        result = native("run", journal, plan)
        journal["status"] = callback_proof(journal, result)
        if STOP_REQUESTED:
            raise InterruptedError("Native helper completed cancellation")
    except BaseException as exc:
        error = exc
        journal.update(status="FAILED", error_type=type(exc).__name__)
    finally:
        durable_json(JOURNAL, journal)
        try:
            recover(journal, plan)
        except BaseException as exc:
            journal.update(status="RECOVERY_REQUIRED", recovery_complete=False, recovery_error=type(exc).__name__)
            durable_json(JOURNAL, journal)
            raise RuntimeError("Recorded maintenance recovery requires attention") from None
    print(json.dumps({"status": journal["status"], "recovery_complete": journal["recovery_complete"],
                      "pif_native_protocol": plan["native_protocol"], "new_restore_databases": False}))
    if error is not None:
        raise SystemExit(1)
    if journal["status"] != "PASS":
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
