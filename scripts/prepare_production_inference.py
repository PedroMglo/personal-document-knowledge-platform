"""Promote this project's offline GPU runtime; preserve legacy containers.

No host daemon, drivers, global Ollama, weights or network configuration changes.
Only the two project runtime containers stop; the replacement uses the same
loopback endpoint. Docker diagnostics stay private and rollback restores them.
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone

import httpx

from knowledge.inference_relay import MODELS
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT

DIRECTORY = ROOT / "local/production/inference"
BASE = "sha256:fe044317d9c4bc314e5d4ca07bfb60dbdc31ea84139244ae06ec67cc38081ce2"
LIBRARIES = "sha256:7c1d98afd200def9e2bad3a377d30829e8d486554b3c818995af5860114ea17f"
LEGACY = ["pdkp-e2e-relay", "pdkp-e2e-ollama"]


def docker(*arguments):
    result = subprocess.run(["docker", *arguments], capture_output=True, timeout=300)
    if result.returncode:
        save(DIRECTORY / "docker-error.private.json", {
            "stdout": result.stdout.decode(errors="replace"), "stderr": result.stderr.decode(errors="replace")})
        raise RuntimeError("Runtime operation failed; diagnostics are private")
    return result.stdout


def compose(*arguments):
    return docker("compose", "--env-file", str(DIRECTORY / "compose.private.env"),
                  "-p", "pdkp-inference", "-f", str(ROOT / "deploy/compose.inference.yaml"), *arguments)


def prepare():
    if (DIRECTORY / "plan.private.json").exists():
        raise RuntimeError("Plan exists; review or apply it, do not replace its bytes")
    for path in [DIRECTORY / "ipc", DIRECTORY / "evidence", DIRECTORY / "models/blobs"]:
        path.mkdir(mode=0o700, parents=True, exist_ok=True)
    legacy = {name: json.loads(docker("inspect", name))[0] for name in LEGACY}
    assert legacy[LEGACY[1]]["Image"] == LIBRARIES
    assert legacy[LEGACY[1]]["HostConfig"]["NetworkMode"] == "none"
    save(DIRECTORY / "legacy-before.private.json", legacy)
    model_root = ROOT / "local/e2e_real/runtime-models"
    for model, digest in MODELS.items():
        name, tag = model.split(":", 1)
        relative = "manifests/registry.ollama.ai/library/" + name + "/" + tag
        source = model_root / relative
        assert hashlib.sha256(source.read_bytes()).hexdigest() == digest
        target = DIRECTORY / "models" / relative
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        target.chmod(0o600)
    for image, tag in [(BASE, "pdkp-knowledge:inference-reviewed-base"),
                       (LIBRARIES, "pdkp-knowledge:inference-reviewed-libraries")]:
        assert json.loads(docker("image", "inspect", image))[0]["Id"] == image
        docker("tag", image, tag)
        assert json.loads(docker("image", "inspect", tag))[0]["Id"] == image
    docker("build", "--pull=false", "--network=none", "-f", str(ROOT / "deploy/Containerfile.inference"),
           "--build-arg", "KNOWLEDGE_BASE=pdkp-knowledge:inference-reviewed-base",
           "--build-arg", "INFERENCE_LIBS_IMAGE=pdkp-knowledge:inference-reviewed-libraries",
           "-t", "pdkp-knowledge:inference-production-20261104", str(ROOT))
    image = json.loads(docker("image", "inspect", "pdkp-knowledge:inference-production-20261104"))[0]
    assert image["Config"]["User"] == "1000:1000" and not image["Config"].get("Volumes")
    runtime = ROOT / "local/runtimes/ollama-0.24.0"
    runtime_manifest = json.loads((runtime / "runtime-manifest.json").read_text())
    assert hashlib.sha256((runtime / "bin/ollama").read_bytes()).hexdigest() == runtime_manifest["binary_sha256"]
    blobs = next(m["Source"] for m in legacy[LEGACY[1]]["Mounts"] if m["Destination"] == "/models/blobs")
    assert blobs == "/usr/share/ollama/.ollama/models/blobs"
    env = DIRECTORY / "compose.private.env"
    env.write_text("KNOWLEDGE_INFERENCE_IMAGE=" + image["Id"] + "\nOLLAMA_RUNTIME_DIR=" + str(runtime)
                   + "\nOLLAMA_BLOBS_DIR=" + blobs + "\n")
    env.chmod(0o600)
    compose("config", "--quiet")
    plan = {"status": "PREPARED", "image": image["Id"], "runtime": "0.24.0",
            "models": MODELS, "legacy_containers_preserved": LEGACY,
            "runtime_binary_sha256": runtime_manifest["binary_sha256"],
            "host_or_global_ollama_changed": False, "weights_copied_or_changed": False}
    save(DIRECTORY / "plan.private.json", plan)
    print(json.dumps(plan), flush=True)


def apply():
    plan = json.loads((DIRECTORY / "plan.private.json").read_text())
    assert plan["status"] == "PREPARED"
    previous = DIRECTORY / "deployment.private.json"
    if previous.exists():
        shutil.copyfile(previous, DIRECTORY / ("deployment-before-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".private.json"))
    result = dict(status="STARTING", image=plan["image"], started_utc=datetime.now(timezone.utc).isoformat())
    save(DIRECTORY / "deployment.private.json", result)
    stopped = []
    try:
        for name in LEGACY:
            row = json.loads(docker("inspect", name))[0]
            if row["State"]["Running"]:
                docker("stop", "--time", "30", name)
                stopped.append(name)
        compose("up", "-d", "--wait", "--wait-timeout", "150")
        rows = {name: json.loads(docker("inspect", "pdkp-inference-" + name + "-1"))[0]
                for name in ["ollama", "relay"]}
        for name, row in rows.items():
            assert row["Image"] == plan["image"] and row["State"]["Health"]["Status"] == "healthy"
            assert row["HostConfig"]["ReadonlyRootfs"] and row["HostConfig"]["CapDrop"] == ["ALL"]
            assert row["HostConfig"]["RestartPolicy"]["Name"] == "unless-stopped"
            assert all(not m["Destination"].startswith("/usr/src/paperless") for m in row["Mounts"])
        backend = rows["ollama"]
        assert backend["HostConfig"]["NetworkMode"] == "none" and not backend["NetworkSettings"]["Ports"]
        assert backend["HostConfig"]["DeviceRequests"]
        assert all(not m["RW"] for m in backend["Mounts"] if m["Destination"].startswith(("/models", "/usr/local")))
        with httpx.Client(base_url="http://127.0.0.1:11435", timeout=10, trust_env=False) as client:
            assert client.get("/api/version").json()["version"] == "0.24.0"
            tags = {m["name"]: m["digest"] for m in client.get("/api/tags").json()["models"]}
            assert tags == MODELS
            assert client.post("/api/pull", json={"model": "external:latest"}).status_code == 404
            assert client.post("/api/generate", json={"model": "unknown"}).status_code == 403
            assert client.get("/api/version", headers={"Origin": "https://external.invalid"}).status_code == 403
        result.update(status="PASS", healthy_services=2, network="none", loopback_port=11435,
                      readonly_weights=True, host_or_global_ollama_changed=False,
                      cpu_cloud_download_fallback=False, gpu_inference_acceptance="PENDING")
        save(DIRECTORY / "deployment.private.json", result)
        print(json.dumps(result), flush=True)
    except BaseException:
        compose("stop")
        for name in reversed(stopped):
            docker("start", name)
        result.update(status="FAILED_ROLLED_BACK", legacy_restarted=stopped)
        save(DIRECTORY / "deployment.private.json", result)
        raise


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["prepare", "apply"])
    parser.add_argument("--revise", action="store_true", help="Preserve the former prepared plan before a corrected build")
    args = parser.parse_args()
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.revise:
        assert args.stage == "prepare"
        plan = DIRECTORY / "plan.private.json"
        assert json.loads(plan.read_text())["status"] == "PREPARED"
        plan.rename(DIRECTORY / ("plan-before-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".private.json"))
    {"prepare": prepare, "apply": apply}[args.stage]()


if __name__ == "__main__":
    main()
