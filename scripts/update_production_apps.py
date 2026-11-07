"""Bounded API/MCP image update with source verification and configuration rollback.

No migrations, Paperless restart, network changes or PIF activation. Credentials
and HTTPS settings are retained. The old image and all data remain available.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone

import httpx

from scripts.apply_private_access import mcp_check
from scripts.apply_production_apps import clients
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--apply", action="store_true", required=True)
    args = parser.parse_args()
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", args.image)
    assert json.loads((DIRECTORY / "application-deployment.private.json").read_text())["status"] == "PASS"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = DIRECTORY / ("image-update-" + stamp)
    directory.mkdir(mode=0o700)
    save(DIRECTORY / "application-image.latest.private.json", {"directory": str(directory)})

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True, timeout=120)
        if result.returncode:
            save(directory / "docker-error.private.json", {"stdout": result.stdout.decode(errors="replace"),
                                                           "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Project image operation failed; diagnostics are private")
        return result.stdout

    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    assert "pdkp-production-reconciler-1" not in active, "Coordinate the PIF drain before an active ingestion update"
    previous = {name: docker("inspect", "--format", "{{.Image}}", name).decode().strip()
                for name in ["pdkp-production-api-1", "pdkp-production-mcp-1"]}
    assert len(set(previous.values())) == 1
    probe = "import pathlib,hashlib,json; print(json.dumps({str(p.relative_to('/app')):hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path('/app/src').rglob('*.py')}))"
    expected = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / "src").rglob("*.py")}
    actual = json.loads(docker("run", "--rm", "--network", "none", "--read-only", "--entrypoint", "python", args.image, "-c", probe))
    assert actual == expected, "Candidate image must contain the exact reviewed sources"
    env = DIRECTORY / "paperless.compose.private.env"
    before = env.read_bytes()
    save(directory / "before.private.json", {"images": previous})
    (directory / "compose-before.private.env").write_bytes(before)
    protected = {name: hashlib.sha256((DIRECTORY / name).read_bytes()).hexdigest()
                 for name in ["api.runtime.json", "mcp.runtime.json", "sync.runtime.json", "identities.json", "credentials.private.json"]}
    text, replacements = re.subn(r"(?m)^KNOWLEDGE_IMAGE=sha256:[a-f0-9]{64}$", "KNOWLEDGE_IMAGE=" + args.image, before.decode())
    assert replacements == 1
    compose = ["compose", "--env-file", str(ROOT / "config/office-images.example.env"), "--env-file", str(env),
               "-p", "pdkp-production", "-f", str(ROOT / "deploy/compose.yaml"),
               "-f", str(ROOT / "deploy/compose.office.yaml"), "-f", str(ROOT / "deploy/compose.knowledge.yaml")]
    state = {"status": "PREPARED", "image": args.image, "previous_images": previous,
             "pif_started": False, "migrations_applied": False, "paperless_restarted": False}
    save(directory / "result.private.json", state)
    try:
        env.write_text(text)
        docker(*compose, "config", "--quiet")
        docker(*compose, "up", "-d", "--no-deps", "--force-recreate", "api", "mcp")
        with httpx.Client(trust_env=False, timeout=3) as client:
            for port, path, status in [(18081, "/healthz", 200), (18082, "/mcp", 401)]:
                for _ in range(60):
                    try:
                        if client.get(f"http://127.0.0.1:{port}" + path).status_code == status:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(1)
                else:
                    raise RuntimeError("Updated API/MCP readiness failed")
        state["clients"] = asyncio.run(clients(expect_empty=False))
        access = json.loads((DIRECTORY / "private-access-candidate-20261103/plan.private.json").read_text())
        credentials = json.loads((DIRECTORY / "credentials.private.json").read_text())
        with httpx.Client(trust_env=False, timeout=30) as client:
            assert client.get(access["urls"]["paperless"] + "/accounts/login/").status_code == 200
            assert client.get(access["urls"]["api"] + "/v1/domains").status_code == 401
        state["https_mcp"] = asyncio.run(mcp_check(access["urls"]["mcp"], credentials["home"]))
        for name, digest in protected.items():
            assert hashlib.sha256((DIRECTORY / name).read_bytes()).hexdigest() == digest
        for name in previous:
            assert docker("inspect", "--format", "{{.Image}}", name).decode().strip() == args.image
        state.update(status="PASS", source_hashes_match=True, credentials_and_https_preserved=True)
        save(directory / "result.private.json", state)
        print(json.dumps({k: v for k, v in state.items() if k not in {"clients", "previous_images"}}))
    except BaseException:
        env.write_bytes(before)
        try:
            docker(*compose, "up", "-d", "--no-deps", "--force-recreate", "api", "mcp")
            asyncio.run(clients(expect_empty=False))
            state["status"] = "FAILED_ROLLED_BACK"
        except BaseException:
            state["status"] = "ROLLBACK_REQUIRED"
        save(directory / "result.private.json", state)
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
