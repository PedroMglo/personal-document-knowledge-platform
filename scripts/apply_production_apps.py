"""Deploy only API/MCP against approved new databases; PIF indexing stays off."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from knowledge.operator import DEFAULT_CONFIG, initialize_current
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY


async def clients(*, expect_empty=True):
    credentials = json.loads((DIRECTORY / "credentials.private.json").read_text())
    results = {}
    with httpx.Client(base_url="http://127.0.0.1:18081", trust_env=False, timeout=30) as client:
        assert client.get("/v1/domains").status_code == 401
        assert client.get("/").status_code == 200
        for name, domains in [("owner", {"home", "personal"}), ("home", {"home"}), ("personal", {"personal"})]:
            headers = {"Authorization": "Bearer " + credentials[name]}
            response = client.get("/v1/domains", headers=headers)
            assert response.status_code == 200 and {row["id"] for row in response.json()} == domains
            for domain in domains:
                response = client.post(f"/v1/domains/{domain}/search", headers=headers,
                                       json={"query": "manual", "mode": "lexical"})
                assert response.status_code == 200
                if expect_empty:
                    assert response.json() == []
            if name != "owner":
                other = "personal" if name == "home" else "home"
                assert client.get(f"/v1/domains/{other}/facts", headers=headers).status_code == 403
            results[name] = {"domains": len(domains), "lexical_empty": True, "rest": "PASS"}
    for name in ["home", "personal"]:
        async with httpx.AsyncClient(headers={"Authorization": "Bearer " + credentials[name]},
                                     trust_env=False, follow_redirects=False, timeout=45) as transport:
            async with streamable_http_client("http://127.0.0.1:18082/mcp", http_client=transport) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    assert len(tools) == 9
                    reply = await session.call_tool("list_knowledge_domains", {})
                    assert not reply.isError
                    data = [json.loads(item.text) for item in reply.content if item.type == "text"]
                    assert data
                    denied = await session.call_tool("search_domain_knowledge", {
                        "domain": "personal" if name == "home" else "home", "query": "manual", "mode": "lexical",
                    })
                    assert denied.isError
                    results[name].update(mcp="PASS", tools=len(tools), mcp_cross_domain_denied=True)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--apply", action="store_true", required=True)
    args = parser.parse_args()
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", args.image)
    assert json.loads((DIRECTORY / "app-preparation.private.json").read_text())["status"] == "PREPARED"
    os.umask(0o077)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    journal_path = DIRECTORY / "application-deployment.private.json"
    assert not journal_path.exists(), "Review an earlier deployment journal before applying again"

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True, timeout=120)
        if result.returncode:
            save(DIRECTORY / "application-docker-error.private.json", {
                "stdout": result.stdout.decode(errors="replace"), "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Production project operation failed; diagnostics are private")
        return result.stdout

    expected = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in (ROOT / "src").rglob("*.py")}
    probe = "import pathlib,hashlib,json; print(json.dumps({str(p.relative_to('/app')):hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path('/app/src').rglob('*.py')}))"
    actual = json.loads(docker("run", "--rm", "--network", "none", "--read-only", "--entrypoint", "python", args.image, "-c", probe))
    assert expected == actual
    env = DIRECTORY / "paperless.compose.private.env"
    content = env.read_text()
    assert "KNOWLEDGE_IMAGE=" not in content
    env.write_text(content + "KNOWLEDGE_IMAGE=" + args.image + "\n")
    compose = ["compose", "--env-file", str(ROOT / "config/office-images.example.env"), "--env-file", str(env),
               "-p", "pdkp-production", "-f", str(ROOT / "deploy/compose.yaml"),
               "-f", str(ROOT / "deploy/compose.office.yaml"), "-f", str(ROOT / "deploy/compose.knowledge.yaml")]
    docker(*compose, "config", "--quiet")
    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    previous = [name for name in ["pdkp-lab-api", "pdkp-lab-mcp"] if name in active]
    state = {"status": "PREPARED", "image": args.image, "previous_running": previous,
             "reconciler_started": False, "source_hashes_match": True, "inference_executed": False}
    save(journal_path, state)
    try:
        if previous:
            docker("stop", "--time", "20", *previous)
        docker(*compose, "up", "-d", "api", "mcp")
        deadline = time.monotonic() + 60
        with httpx.Client(trust_env=False, timeout=3) as client:
            for port, path, status in [(18081, "/healthz", 200), (18082, "/mcp", 401)]:
                while True:
                    try:
                        if client.get(f"http://127.0.0.1:{port}" + path).status_code == status:
                            break
                    except httpx.TransportError:
                        pass
                    if time.monotonic() > deadline:
                        raise RuntimeError("Production API/MCP liveness failed")
                    time.sleep(1)
        state["clients"] = asyncio.run(clients())
        candidate = DIRECTORY / ("operator-profiles-" + stamp + ".private.json")
        initialize_current(candidate)
        if DEFAULT_CONFIG.exists():
            backup = DIRECTORY / ("operator-before-" + stamp + ".private.json")
            shutil.copyfile(DEFAULT_CONFIG, backup)
            backup.chmod(0o600)
        DEFAULT_CONFIG.parent.mkdir(mode=0o700, exist_ok=True)
        os.replace(candidate, DEFAULT_CONFIG)
        state.update(status="PASS", operator_profiles_updated=True,
                     knowledge_databases_initially_empty=True, legacy_services_preserved_stopped=True)
        save(journal_path, state)
        print(json.dumps({"status": "PASS", "production_api_and_mcp": True,
                          "real_clients": True, "tools": 9, "cross_domain_denied": True,
                          "fresh_credentials": True, "inference_executed": False,
                          "reconciler_started": False, "legacy_services_preserved": True}))
    except BaseException:
        subprocess.run(["docker", *compose, "stop", "api", "mcp"], capture_output=True, timeout=90)
        for name in previous:
            docker("start", name)
        state.update(status="FAILED_LEGACY_PORTALS_RESTORED")
        save(journal_path, state)
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "application-error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
