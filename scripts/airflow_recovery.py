"""One-off application capture and isolated recovery for the Airflow deployment."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from knowledge.airflow_recovery import capture, copy_to_mount, restore
from knowledge.backup import file_digest


def check_airflow_maintenance(settings, release):
    checkout = Path(settings["manager_checkout"])
    python = Path(settings["manager_python"])
    environment = settings["environment"]
    operation_id = settings["operation_id"]
    command = checkout / "scripts/project_maintenance.py"
    if not checkout.is_absolute() or not python.is_absolute() or not command.is_file():
        raise ValueError("An approved local Airflow-Management checkout and Python are required")
    process = subprocess.run(
        [python, "-B", command, "check", "pdkp", "--environment", environment,
         "--release", release, "--operation-id", operation_id],
        cwd=checkout, env={"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1"},
        capture_output=True, check=True, text=True, timeout=60,
    )
    receipt = json.loads(process.stdout)
    expected = {"project_id": "pdkp", "environment": environment, "release": release, "operation_id": operation_id}
    window = receipt.get("window_id")
    if (receipt.get("phase") != "held" or any(receipt.get(key) != value for key, value in expected.items())
            or not isinstance(window, str) or not re.fullmatch(r"[a-f0-9]{32}", window)):
        raise ValueError("The Airflow maintenance receipt has a different scope")
    return expected | {"window_id": window}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    backup = commands.add_parser("capture")
    backup.add_argument("manifest", type=Path, help="Private JSON mapping database slots to environment variable names")
    backup.add_argument("output", type=Path)
    backup.add_argument("--key", type=Path, required=True)
    backup.add_argument("--quiesced", required=True, action="store_true", help="Confirm application maintenance is held")

    copy = commands.add_parser("copy-offsite")
    copy.add_argument("archive", type=Path)
    copy.add_argument("mount", type=Path)
    copy.add_argument("--filesystem-uuid", required=True)
    copy.add_argument("--project-directory", default="pdkp-airflow")

    recovery = commands.add_parser("restore")
    recovery.add_argument("archive", type=Path)
    recovery.add_argument("directory", type=Path)
    recovery.add_argument("--key", type=Path, required=True)
    recovery.add_argument("--admin-dsn-env", required=True)
    recovery.add_argument("--target-cluster", required=True)
    recovery.add_argument("--release", required=True)
    args = parser.parse_args()
    try:
        if args.action == "capture":
            manifest = json.loads(args.manifest.read_text())
            release = manifest["release"]
            archive = capture(args.output, args.key, {slot: os.environ[name] for slot, name in manifest["databases"].items()},
                              {name: Path(path) for name, path in manifest["files"].items()},
                              release=release, quiesced=args.quiesced,
                              verify_maintenance=lambda: check_airflow_maintenance(manifest["maintenance"], release))
            result = {"status": "CAPTURE_VERIFIED", "archive": archive.name, "sha256": file_digest(archive)}
        elif args.action == "copy-offsite":
            archive = copy_to_mount(args.archive, args.mount, filesystem_uuid=args.filesystem_uuid,
                                    project_directory=args.project_directory)
            result = {"status": "COPY_VERIFIED", "archive": archive.name, "sha256": file_digest(archive)}
        else:
            names = restore(args.archive, args.key, args.directory, os.environ[args.admin_dsn_env],
                            target_cluster=args.target_cluster, release=args.release)
            result = {"status": "DATABASES_RESTORED", "databases": sorted(names)}
    except Exception as error:
        parser.exit(1, f"PDKP recovery {args.action} failed ({type(error).__name__})\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
