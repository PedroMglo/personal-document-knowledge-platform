"""Read local service health and the latest Airflow deployment and backup receipts."""

import argparse
import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import httpx

from knowledge.db import ROOT
from knowledge.inference_relay import MODELS
from scripts.airflow_production_evidence import DAGS, check_deployment

DIRECTORY = ROOT / "local/production"
MANAGER_RECEIPT = Path.home() / "Projects/Airflow-Management/.local/environments/prd/deployments/current.json"
ARCHIVE_NAME = re.compile(r"pdkp-(\d{8}T\d{12}Z)\.enc")
DIGEST = re.compile(r"[a-f0-9]{64}")


def deployment_status(path):
    try:
        if path.is_symlink():
            raise ValueError("The deployment receipt must be a regular file")
        receipt = json.loads(path.read_bytes())
        release = next(project["commit"] for project in receipt["projects"] if project["id"] == "pdkp")
        check_deployment(receipt, release)
    except (OSError, KeyError, TypeError, ValueError, StopIteration) as error:
        return {"ready": False, "error_code": type(error).__name__}
    return {"ready": True, "release": release, "dag_ids": list(DAGS)}


def backup_status(path, release, *, now=None):
    if path.is_symlink() or not path.is_file():
        return {"ready": False, "daily": "NOT_CONFIGURED"}
    record = json.loads(path.read_bytes())
    if record.get("released") is not True:
        return {"ready": False, "daily": "RECOVERY_PENDING"}
    archive = record.get("archive") or {}
    name, sha256 = archive.get("name", ""), archive.get("sha256", "")
    match = ARCHIVE_NAME.fullmatch(name)
    if not match or not DIGEST.fullmatch(sha256):
        return {"ready": False, "daily": "CAPTURE_UNVERIFIED"}
    if not release or record.get("release") != release or record.get("environment") != "prd":
        return {"ready": False, "daily": "DEPLOYMENT_SCOPE_MISMATCH"}
    copy = record.get("independent_copy") or {}
    if (copy.get("status"), copy.get("archive"), copy.get("sha256")) != ("COPY_VERIFIED", name, sha256) or not copy.get(
        "filesystem_uuid"
    ):
        return {"ready": False, "daily": "COPY_PENDING"}
    captured = datetime.strptime(match[1], "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)
    age = ((now or datetime.now(UTC)) - captured).total_seconds() / 3600
    ready = 0 <= age <= 48
    result = {"ready": ready, "daily": "PASS" if ready else "CAPTURE_TIME_OUTSIDE_WINDOW",
              "release": release, "archive": name, "hours_since_capture": round(age, 2),
              "offsite_verified": True}
    if pending := record.get("pending_copies"):
        result["pending_independent_copies"] = len(pending)
    return result


def command_output(*args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=10)
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def service_status(client):
    services = {}
    for name, url, expected in (
        ("paperless", "http://127.0.0.1:18080/accounts/login/", 200),
        ("knowledge_api", "http://127.0.0.1:18081/healthz", 200),
        ("mcp_authentication_boundary", "http://127.0.0.1:18082/mcp", 401),
    ):
        try:
            response = client.get(url)
            services[name] = {"http_status": response.status_code, "ready": response.status_code == expected}
        except httpx.HTTPError as error:
            services[name] = {"ready": False, "error_code": type(error).__name__}
    return services


def model_status(client):
    try:
        version = client.get("http://127.0.0.1:11435/api/version").raise_for_status().json()["version"]
        tags = client.get("http://127.0.0.1:11435/api/tags").raise_for_status().json()["models"]
        installed = {row["name"]: row["digest"] for row in tags}
        return {"ready": version == "0.24.0" and installed == MODELS, "runtime": version,
                "models_pinned": len(installed)}
    except (httpx.HTTPError, KeyError, ValueError) as error:
        return {"ready": False, "error_code": type(error).__name__}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployment-receipt", type=Path, default=MANAGER_RECEIPT)
    parser.add_argument("--backup-journal", type=Path, default=DIRECTORY / "airflow-backup.json")
    args = parser.parse_args()
    deployment = deployment_status(args.deployment_receipt)
    backup = backup_status(args.backup_journal, deployment.get("release"))

    with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
        services, models = service_status(client), model_status(client)
    gpu = command_output("nvidia-smi", "--query-gpu=name", "--format=csv,noheader").strip()
    timer = command_output("systemctl", "--user", "show", "pdkp-backup.timer",
                           "--property=ActiveState", "--property=UnitFileState")
    properties = dict(line.split("=", 1) for line in timer.splitlines() if "=" in line)
    timer_ready = properties.get("ActiveState") == "active" and properties.get("UnitFileState") == "enabled"
    complete = (deployment["ready"] and backup["ready"] and models["ready"] and bool(gpu)
                and timer_ready and all(value["ready"] for value in services.values()))
    print(json.dumps({"status": "READY" if complete else "ACTION_REQUIRED",
                      "services": services, "local_models": models, "nvidia_available": bool(gpu),
                      "deployment": deployment, "backup": backup, "backup_timer_ready": timer_ready,
                      "inference_executed": False}, indent=2))
    return 0 if complete else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "UNAVAILABLE", "error_code": type(error).__name__, "inference_executed": False}))
        raise SystemExit(1) from None
