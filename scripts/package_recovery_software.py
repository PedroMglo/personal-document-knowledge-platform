"""Offline recovery software: custom images, installed Ollama and two pinned models.

Public software only; no container volumes/environment, documents, credentials,
cofre, key or other projects' models. Never downloads, installs or runs inference.
"""

import json
import os
import re
import shutil
import subprocess
import tarfile
from datetime import UTC, datetime
from pathlib import Path

from knowledge.airflow_backup_cycle import write_journal
from knowledge.backup import copy_offsite, file_digest
from knowledge.db import ROOT
from knowledge.inference_relay import MODELS
from scripts.ci_inference_smoke import APPLICATION_LABEL, REVISION_LABEL
from scripts.production_status import DIRECTORY, MANAGER_RECEIPT, deployment_status
from scripts.promote_airflow_application import ENTRYPOINT


def checked_images(services, metadata, release):
    paperless, api, mcp, ollama = services
    pins = set(services)
    images = {image["Id"]: image for image in metadata}
    if (api != mcp or len(pins) != 3 or set(images) != pins
            or any(not re.fullmatch(r"sha256:[a-f0-9]{64}", pin) for pin in pins)):
        raise ValueError("The backup requires one immutable image per application, Paperless and inference")
    application = images[api]["Config"]
    inference = images[ollama]["Config"]
    if (application.get("Entrypoint") != ENTRYPOINT
            or (application.get("Labels") or {}).get(REVISION_LABEL) != release
            or inference.get("Entrypoint") != ["python", "-m", "knowledge.inference_runtime"]
            or (inference.get("Labels") or {}).get(REVISION_LABEL) != release
            or (inference.get("Labels") or {}).get(APPLICATION_LABEL) != api):
        raise ValueError("The running images do not belong to the effective Airflow release")
    return {"paperless": paperless, "knowledge": api, "inference": ollama}


def main():
    if not __debug__:
        raise ValueError("Software recovery requires enabled Python assertions")
    os.umask(0o077)
    external = Path("/mnt/sdisk-ssd-ext")
    assert external.is_mount()
    runtime = ROOT / "local/runtimes/ollama-0.24.0"
    assert file_digest(runtime / "bin/ollama") == "b2e45ade9cb754a079f74645e1183d613f582d98f7354b05f4f9a5bd81f8e0c9"
    model_root = DIRECTORY / "inference/models"
    manifests = sorted((model_root / "manifests").rglob("*"))
    manifests = [path for path in manifests if path.is_file()]
    assert len(manifests) == len(MODELS)
    blobs = {}
    manifest_pins = {}
    for path in manifests:
        digest = file_digest(path)
        assert digest in MODELS.values()
        manifest_pins[str(path.relative_to(model_root))] = digest
        value = json.loads(path.read_text())
        for item in [value["config"], *value["layers"]]:
            pin = item["digest"]
            assert re.fullmatch(r"sha256:[0-9a-f]{64}", pin)
            blobs[pin.replace(":", "-")] = pin.removeprefix("sha256:")
    for path in runtime.rglob("*"):
        if path.is_symlink():
            assert path.resolve().is_relative_to(runtime.resolve()), "Only reviewed internal runtime links"
    deployment = deployment_status(MANAGER_RECEIPT)
    if not deployment["ready"]:
        raise ValueError("An effective PDKP production release is required")
    release = deployment["release"]
    names = ["pdkp-production-paperless-1", "pdkp-production-api-1", "pdkp-production-mcp-1",
             "pdkp-inference-ollama-1"]
    result = subprocess.run(["docker", "inspect", "--type", "container", "--format", "{{.Image}}", *names],
                            capture_output=True, text=True, timeout=30, check=True)
    services = result.stdout.splitlines()
    info = json.loads(subprocess.run(["docker", "image", "inspect", *sorted(set(services))],
                                    capture_output=True, timeout=30, check=True).stdout)
    pins = checked_images(services, info, release)
    images = sorted(pins.values())
    for image in info:
        for entry in image["Config"].get("Env", []):
            key, value = entry.split("=", 1)
            if any(term in key.upper() for term in ["PASSWORD", "SECRET_KEY", "PRIVATE_KEY"]) or key.upper().endswith(("_TOKEN", "_API_KEY")):
                assert not value, "No secret-bearing image environment may enter software recovery"
    mounted = json.loads(subprocess.run(["docker", "inspect", names[-1]], capture_output=True, timeout=30, check=True).stdout)[0]
    assert any(m["Destination"] == "/models/blobs" and m["Source"] == "/usr/share/ollama/.ollama/models/blobs"
               and not m["RW"] for m in mounted["Mounts"])
    # The host store belongs to the ollama account. Read only the manifest's
    # public blobs through its existing RO mount; never change host permissions.
    blob_bytes = sum(json.loads(path.read_text())["config"]["size"] + sum(
        item["size"] for item in json.loads(path.read_text())["layers"]) for path in manifests)
    required = sum(image["Size"] for image in info) + blob_bytes * 2
    required += sum(path.stat().st_size for path in runtime.rglob("*") if path.is_file())
    assert shutil.disk_usage(DIRECTORY).free > required * 2 and shutil.disk_usage(external).free > required * 2
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    directory = DIRECTORY / ("software-recovery-" + stamp)
    directory.mkdir(mode=0o700)
    weights = directory / "model-blobs"
    weights.mkdir(mode=0o700)
    for filename, digest in blobs.items():
        target = weights / filename
        subprocess.run(["docker", "cp", names[-1] + ":/models/blobs/" + filename, str(target)],
                       capture_output=True, timeout=300, check=True)
        assert target.is_file() and not target.is_symlink() and file_digest(target) == digest
        target.chmod(0o600)
    image_file = directory / "images.tar"
    subprocess.run(["docker", "image", "save", "--output", str(image_file), *images], capture_output=True, timeout=900, check=True)
    print(json.dumps({"stage": "images_saved", "images": len(images)}), flush=True)
    manifest = {"kind": "offline-public-software-recovery", "private_documents_or_credentials_included": False,
        "container_volumes_included": False, "release": release, "images": pins,
        "images_tar_sha256": file_digest(image_file),
        "ollama": {"version": "0.24.0", "binary_sha256": file_digest(runtime / "bin/ollama")},
        "models": MODELS, "model_manifests": manifest_pins,
        "blobs": blobs}
    write_journal(directory / "SOFTWARE_MANIFEST.json", manifest)
    archive = directory / ("pdkp-software-" + stamp + ".tar")
    with tarfile.open(archive, "w") as bundle:
        bundle.add(image_file, arcname="images.tar")
        bundle.add(directory / "SOFTWARE_MANIFEST.json", arcname="SOFTWARE_MANIFEST.json")
        bundle.add(runtime, arcname="ollama/runtime-0.24.0")
        for path in manifests:
            bundle.add(path, arcname="ollama/models/" + str(path.relative_to(model_root)))
        for name in blobs:
            bundle.add(weights / name, arcname="ollama/models/blobs/" + name)
    print(json.dumps({"stage": "software_bundle_created", "model_count": len(MODELS), "inference_executed": False}), flush=True)
    copied = copy_offsite(archive, external / "personal-document-knowledge-platform/software")
    checksum = file_digest(copied)
    assert checksum == file_digest(archive)
    report = {"status": "PASS", "kind": manifest["kind"], "archive": archive.name, "sha256": checksum,
        "bytes": archive.stat().st_size, "release": release, "custom_images": len(pins),
        "installed_models": len(MODELS),
        "runtime_version": "0.24.0", "offsite_sha256_matches": True,
        "private_documents_or_credentials_included": False, "models_downloaded_or_changed": False,
        "inference_executed": False}
    write_journal(directory / "result.private.json", report)
    write_journal(DIRECTORY / "software-recovery.latest.private.json", {"directory": str(directory)})
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        write_journal(DIRECTORY / "software-recovery-error.private.json", {
            "error_type": type(exc).__name__, "traceback": traceback.format_exc(),
        })
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
