"""One-off application capture and isolated recovery for the Airflow deployment."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from knowledge.airflow_backup_cycle import (
    archive_details,
    backup_journal_lock,
    run_cycle,
    staged_volume_files,
    verify_airflow_state,
    worker_volume_sources,
    write_journal,
)
from knowledge.airflow_recovery import capture, copy_to_mount, restore
from knowledge.backup import file_digest


def airflow_maintenance(settings, release, action):
    checkout = Path(settings["manager_checkout"])
    python = Path(settings["manager_python"])
    environment = settings["environment"]
    operation_id = settings["operation_id"]
    command = checkout / "scripts/project_maintenance.py"
    if not checkout.is_absolute() or not python.is_absolute() or not command.is_file():
        raise ValueError("An approved local Airflow-Management checkout and Python are required")
    process = subprocess.run(
        [python, "-B", command, action, "pdkp", "--environment", environment,
         "--release", release, "--operation-id", operation_id],
        cwd=checkout, env={"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1"},
        capture_output=True, check=True, text=True, timeout=60,
    )
    receipt = json.loads(process.stdout)
    expected = {"project_id": "pdkp", "environment": environment, "release": release, "operation_id": operation_id}
    window = receipt.get("window_id")
    phase = receipt.get("phase")
    phases = {"enter": {"held"}, "check": {"held"}, "leave": {"released", "absent"}}
    if (phase not in phases[action] or any(receipt.get(key) != value for key, value in expected.items())
            or (phase != "absent" and (not isinstance(window, str) or not re.fullmatch(r"[a-f0-9]{32}", window)))):
        raise ValueError("The Airflow maintenance receipt has a different scope")
    return expected | {"window_id": window} if phase != "absent" else expected


def check_airflow_maintenance(settings, release):
    return airflow_maintenance(settings, release, "check")


def copy_receipt(source, expected, args):
    archive = copy_to_mount(source, args.mount, filesystem_uuid=args.filesystem_uuid,
                            project_directory=args.project_directory, expected_sha256=expected)
    return {"status": "COPY_VERIFIED", "archive": archive.name, "sha256": expected,
            "filesystem_uuid": args.filesystem_uuid}


def copy_completed_cycle(args):
    with backup_journal_lock(args.journal):
        record = json.loads(args.journal.read_text())
        pending = record.get("pending_copies", [])
        latest = record.get("archive")
        if record.get("released") is not True or not (latest or pending):
            raise ValueError("The operation must have a verified capture and confirmed service recovery")

        result = None
        if latest:
            name, digest = archive_details(latest)
            result = copy_receipt(args.output / name, digest, args)
            record["independent_copy"] = result
            write_journal(args.journal, record)

        recovered = 0
        while pending:
            name, digest = archive_details(pending[0])
            copy = copy_receipt(args.output / name, digest, args)
            if not latest:
                result = copy
            pending.pop(0)
            if not pending:
                record.pop("pending_copies")
            write_journal(args.journal, record)
            recovered += 1
        return result | {"recovered_pending_copies": recovered} if recovered else result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    backup = commands.add_parser("capture")
    backup.add_argument("manifest", type=Path, help="Private JSON mapping database slots to environment variable names")
    backup.add_argument("output", type=Path)
    backup.add_argument("--key", type=Path, required=True)
    backup.add_argument("--quiesced", required=True, action="store_true", help="Confirm application maintenance is held")

    cycle = commands.add_parser("cycle")
    cycle.add_argument("manifest", type=Path)
    cycle.add_argument("output", type=Path)
    cycle.add_argument("--key", type=Path, required=True)
    cycle.add_argument("--journal", type=Path, required=True)

    resume = commands.add_parser("resume")
    resume.add_argument("manifest", type=Path)
    resume.add_argument("--journal", type=Path, required=True)

    copy = commands.add_parser("copy-offsite")
    copy.add_argument("archive", type=Path)
    copy.add_argument("mount", type=Path)
    copy.add_argument("--filesystem-uuid", required=True)
    copy.add_argument("--project-directory", default="pdkp-airflow")

    copy_cycle = commands.add_parser("copy-cycle")
    copy_cycle.add_argument("journal", type=Path)
    copy_cycle.add_argument("output", type=Path)
    copy_cycle.add_argument("mount", type=Path)
    copy_cycle.add_argument("--filesystem-uuid", required=True)
    copy_cycle.add_argument("--project-directory", default="pdkp-airflow")

    recovery = commands.add_parser("restore")
    recovery.add_argument("archive", type=Path)
    recovery.add_argument("directory", type=Path)
    recovery.add_argument("--key", type=Path, required=True)
    recovery.add_argument("--admin-dsn-env", required=True)
    recovery.add_argument("--target-cluster", required=True)
    recovery.add_argument("--release", required=True)
    recovery.add_argument("--expected-sha256", help="SHA-256 recorded by the independent copy")
    recovery.add_argument("--environment", choices=("dev", "prd"), help="Match the authenticated capture environment")
    args = parser.parse_args()
    try:
        if args.action == "capture":
            manifest = json.loads(args.manifest.read_text())
            release = manifest["release"]
            files = {name: Path(path) for name, path in manifest["files"].items()}
            worker = verify_airflow_state(manifest["maintenance"], release, files)

            def held():
                window = check_airflow_maintenance(manifest["maintenance"], release)
                if verify_airflow_state(manifest["maintenance"], release, files) != worker:
                    raise RuntimeError("The Airflow worker or state volumes changed in the backup window")
                return window

            dsns = {slot: os.environ[name] for slot, name in manifest["databases"].items()}
            with staged_volume_files(args.output, files, worker_volume_sources(worker), held) as staged:
                archive = capture(args.output, args.key, dsns, staged, release=release, quiesced=args.quiesced,
                                  verify_maintenance=held)
            result = {"status": "CAPTURE_VERIFIED", "archive": archive.name, "sha256": file_digest(archive)}
        elif args.action in {"cycle", "resume"}:
            manifest = json.loads(args.manifest.read_text())
            release = manifest["release"]

            def maintenance(action, operation_id):
                return airflow_maintenance(manifest["maintenance"] | {"operation_id": operation_id}, release, action)

            result = run_cycle(manifest, args.journal, maintenance, recover=args.action == "resume",
                               output=getattr(args, "output", None), key=getattr(args, "key", None))
        elif args.action == "copy-cycle":
            result = copy_completed_cycle(args)
        elif args.action == "copy-offsite":
            source = args.archive
            if source.is_symlink() or not source.is_file():
                raise ValueError("A regular encrypted recovery archive is required")
            result = copy_receipt(source, file_digest(source), args)
        else:
            names = restore(args.archive, args.key, args.directory, os.environ[args.admin_dsn_env],
                            target_cluster=args.target_cluster, release=args.release,
                            expected_sha256=args.expected_sha256, environment=args.environment)
            result = {"status": "DATABASES_RESTORED", "databases": sorted(names), "archive": args.archive.name,
                      "release": args.release, "target_cluster": args.target_cluster}
            if args.expected_sha256 is not None:
                result["sha256"] = args.expected_sha256
            if args.environment is not None:
                result["environment"] = args.environment
    except Exception as error:
        parser.exit(1, f"PDKP recovery {args.action} failed ({type(error).__name__})\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
