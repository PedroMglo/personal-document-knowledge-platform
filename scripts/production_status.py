"""Read-only daily operation status. Never submits jobs or loads an AI model."""

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import httpx

from knowledge.inference_relay import MODELS
from scripts.production_databases import DIRECTORY


def key_custody():
    path = DIRECTORY / "key-custody.private.json"
    confirmed = path.exists() and json.loads(path.read_text()).get("production", {}).get("confirmed_by_owner") is True
    return "OWNER_CONFIRMED_PRODUCTION" if confirmed else "OWNER_CONFIRMATION_PENDING"


def backup_status():
    pointer = DIRECTORY / "daily-backups/latest.private.json"
    if not pointer.exists():
        return {"daily": "NOT_YET_CONFIGURED", "external_mounted": Path("/mnt/sdisk-ssd-ext").is_mount(),
                "independent_key_custody": key_custody()}
    directory = Path(json.loads(pointer.read_text())["directory"])
    if directory.parent != DIRECTORY / "daily-backups":
        raise ValueError("Invalid backup status reference")
    journal = directory / "maintenance.private.json"
    value = json.loads(journal.read_text())
    return {"daily": value["status"], "restart_required": value.get("restart_required", False),
            "offsite_verified": value.get("offsite_verified", False),
            "hours_since_update": round((datetime.now(timezone.utc) - datetime.strptime(directory.name, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)).total_seconds() / 3600, 2),
            "external_mounted": Path("/mnt/sdisk-ssd-ext").is_mount(),
            "independent_key_custody": key_custody()}


def coordinator_status():
    path = DIRECTORY / "maintenance-operation.private.json"
    if not path.exists():
        return {"ready": False, "status": "NOT_CONFIGURED"}
    value = json.loads(path.read_text())
    complete = value.get("recovery_complete") is True and not value.get("reconciler_restart_required")
    return {"ready": complete and value.get("status") == "PASS", "status": value.get("status"),
            "recovery_complete": complete, "native_protocol": value.get("native_protocol")}


def credential_status():
    refs_path = DIRECTORY / "pif-credential-refs.private.json"
    if refs_path.exists():
        refs = json.loads(refs_path.read_text())["roles"]
        remaining = []
        for role in refs.values():
            directory = Path(role["host_directory"])
            token = directory / "token"
            assert token.is_file() and not token.is_symlink() and token.stat().st_mode & 0o077 == 0
            metadata = json.loads((directory / "profile.json").read_text())
            expires = metadata["expires_at"]
            expiry = datetime.fromtimestamp(expires, timezone.utc) if isinstance(expires, (int, float)) else datetime.fromisoformat(expires.replace("Z", "+00:00"))
            remaining.append((expiry - datetime.now(timezone.utc)).total_seconds() / 3600)
        return {"ready": len(remaining) == 4 and min(remaining) >= 24, "profiles": len(remaining),
                "minimum_remaining_hours": round(min(remaining), 1), "authority": "PIF_OWNER_STABLE_ROLE_DIRECTORIES",
                "renewal_required_within_24h": min(remaining) < 24}
    path = DIRECTORY / "pif-identities/metadata.private.json"
    if not path.exists():
        return {"ready": False, "profiles": 0}
    profiles = json.loads(path.read_text())["profiles"]
    assert set(profiles) == {domain + "." + role for domain in ["home", "personal"] for role in ["runner", "verifier"]}
    remaining = []
    for profile in profiles.values():
        token = path.parent / profile["file"]
        assert token.parent == path.parent and token.is_file() and not token.is_symlink() and token.stat().st_mode & 0o077 == 0
        remaining.append((datetime.fromisoformat(profile["expires_at"]) - datetime.now(timezone.utc)).total_seconds() / 3600)
    return {"ready": min(remaining) >= 24, "profiles": len(profiles),
            "minimum_remaining_hours": round(min(remaining), 1), "renewal_required_within_24h": min(remaining) < 24}


def main():
    result = {"services": {}, "inference_executed": False}
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
        for name, url, expected in [
            ("paperless", "http://127.0.0.1:18080/accounts/login/", 200),
            ("knowledge_api", "http://127.0.0.1:18081/healthz", 200),
            ("mcp_authentication_boundary", "http://127.0.0.1:18082/mcp", 401),
            ("central_pif_readiness", "https://pif.tailbdd92e.ts.net/health/ready", 200),
        ]:
            try:
                response = client.get(url)
                result["services"][name] = {"http_status": response.status_code, "ready": response.status_code == expected}
            except httpx.HTTPError as exc:
                result["services"][name] = {"ready": False, "error_code": type(exc).__name__}
        try:
            version = client.get("http://127.0.0.1:11435/api/version")
            version.raise_for_status()
            tags = client.get("http://127.0.0.1:11435/api/tags")
            tags.raise_for_status()
            installed = {row["name"]: row["digest"] for row in tags.json()["models"]}
            result["local_models"] = {"ready": version.json()["version"] == "0.24.0" and installed == MODELS,
                                      "runtime": version.json()["version"], "models_pinned": len(installed)}
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            result["local_models"] = {"ready": False, "error_code": type(exc).__name__}
    active = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True, timeout=10)
    result["reconciler"] = "RUNNING" if active.returncode == 0 and "pdkp-production-reconciler-1" in active.stdout.splitlines() else "STOPPED_OR_UNAVAILABLE"
    gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.used", "--format=csv,noheader,nounits"],
                         capture_output=True, text=True, timeout=10)
    result["nvidia_available"] = gpu.returncode == 0 and bool(gpu.stdout.strip())
    result["backup"] = backup_status()
    result["backup_coordinator"] = coordinator_status()
    maintenance = json.loads((DIRECTORY / "maintenance-plan.private.json").read_text())
    if maintenance.get("version") == 2:
        from scripts.pif_backup_contract import validate

        try:
            validate(maintenance, require_trusted=True)
            result["backup_maintenance_contract"] = {"ready": True, "protocol": maintenance["native_protocol"]}
        except (AssertionError, OSError, ValueError):
            result["backup_maintenance_contract"] = {"ready": False, "protocol": maintenance["native_protocol"]}
    else:
        result["backup_maintenance_contract"] = {"ready": (
            hashlib.sha256(Path(maintenance["native_script"]).read_bytes()).hexdigest() == maintenance["native_sha256"]
            and hashlib.sha256((DIRECTORY.parents[1] / "scripts/daily_production_backup.py").read_bytes()).hexdigest() == maintenance["callback_sha256"])}
    result["pif_credentials"] = credential_status()
    for key, unit in [("backup_timer", "pdkp-backup.timer"), ("pif_rotation_timer", "pif-identity-rotation.timer")]:
        timer = subprocess.run(["systemctl", "--user", "show", unit, "--property=ActiveState", "--property=UnitFileState"],
                               capture_output=True, text=True, timeout=10)
        properties = dict(line.split("=", 1) for line in timer.stdout.splitlines() if "=" in line)
        result[key] = {"active": properties.get("ActiveState") == "active", "enabled": properties.get("UnitFileState") == "enabled"}
    complete = (all(value["ready"] for value in result["services"].values()) and result["local_models"]["ready"]
                and result["nvidia_available"] and result["reconciler"] == "RUNNING"
                and result["backup"]["daily"] == "PASS" and result["backup"].get("hours_since_update", 999) <= 48
                and not result["backup"].get("restart_required") and result["pif_credentials"]["ready"]
                and result["backup_timer"]["active"] and result["backup_timer"]["enabled"])
    complete = complete and result["backup_maintenance_contract"]["ready"]
    complete = complete and result["backup_coordinator"]["ready"]
    complete = complete and all(result["pif_rotation_timer"].values())
    result["status"] = "READY" if complete else "ACTION_REQUIRED"
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if complete else 2)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "UNAVAILABLE", "error_code": type(exc).__name__, "inference_executed": False}))
        raise SystemExit(1) from None
