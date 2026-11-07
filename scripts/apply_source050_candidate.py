"""Reversible QA-only image update, with real authenticated REST/MCP checks.

Only the four existing source050 services are eligible. Does not migrate SQL,
rotate credentials, invoke inference, or change the personal production cluster.
Docker diagnostics and rollback metadata stay private; failed containers remain.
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
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", args.image):
        raise ValueError("An immutable local image ID is required")
    os.umask(0o077)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = ROOT / "local/e2e_real" / ("application-update-" + stamp)
    directory.mkdir(mode=0o700)
    save(ROOT / "local/e2e_real/application-update.latest.private.json", {"directory": str(directory)})
    journal = {"image": args.image, "services": {}, "inference_executed": False}

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True)
        if result.returncode:
            save(directory / "docker-error.private.json", {
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace"),
            })
            raise RuntimeError("Docker operation failed; diagnostics are private")
        return result.stdout

    image = json.loads(docker("image", "inspect", args.image))[0]
    assert image["Config"]["User"] == "1000:1000"
    assert not image["Config"].get("Volumes"), "Application image must not inherit archive volumes"
    files = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in (ROOT / "src").rglob("*.py")}
    probe = (
        "import hashlib,json,pathlib; print(json.dumps({"
        "str(p.relative_to('/app')):hashlib.sha256(p.read_bytes()).hexdigest() "
        "for p in pathlib.Path('/app/src').rglob('*.py')}))"
    )
    actual = json.loads(docker("run", "--rm", "--network", "none", "--read-only",
                               "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
                               "--entrypoint", "python", args.image, "-c", probe))
    assert files == actual, "Candidate must contain the current application sources"
    journal["source_hashes_match"] = True
    journal["source_files"] = len(files)
    for key, ports in [("source050", (18220, 18221)), ("source050-real", (18222, 18223))]:
        runtime = ROOT / "local/e2e_real" / key / "app-runtime"
        for service, port in zip(["api", "mcp"], ports, strict=True):
            name = "pdkp-" + key + "-" + service
            old = json.loads(docker("inspect", name))[0]
            assert old["State"]["Running"] and old["HostConfig"]["NetworkMode"] == "host"
            assert old["Config"]["Cmd"] == ["serve" if service == "api" else "mcp-http", "--port", str(port)]
            expected = {
                "/runtime/domains.yaml": str(runtime / "domains.yaml"),
                "/runtime/identities.json": str(runtime / "identities.json"),
                "/runtime/" + service + ".runtime.json": str(runtime / (service + ".runtime.json")),
            }
            assert {m["Destination"]: m["Source"] for m in old["Mounts"]} == expected
            assert not any(m["RW"] for m in old["Mounts"])
            save(directory / (name + ".before.private.json"), old)
            journal["services"][name] = {
                "backup": name + "-before-" + stamp, "port": port,
                "runtime": str(runtime), "service": service, "updated": False,
            }
    save(directory / "journal.private.json", journal)
    if not args.apply:
        print(json.dumps({"status": "PLAN", "services": 4, "source_hashes_match": True}))
        return
    changed = []
    try:
        for name, row in journal["services"].items():
            docker("stop", "--time", "20", name)
            docker("rename", name, row["backup"])
            changed.append(name)
            row["previous_preserved"] = True
            save(directory / "journal.private.json", journal)
            command = [
                "run", "-d", "--name", name, "--network", "host", "--init",
                "--user", "1000:1000", "--read-only", "--cap-drop", "ALL",
                "--security-opt", "no-new-privileges", "--pids-limit", "128",
                "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
                "--log-opt", "max-size=10m", "--log-opt", "max-file=3",
                "--label", "pdkp.scope=qa-source050",
                "-e", "KNOWLEDGE_CONFIG=/runtime/domains.yaml",
                "-e", "KNOWLEDGE_IDENTITIES_FILE=/runtime/identities.json",
                "-e", "KNOWLEDGE_RUNTIME_ENV_FILE=/runtime/" + row["service"] + ".runtime.json",
            ]
            for filename in ["domains.yaml", "identities.json", row["service"] + ".runtime.json"]:
                command += ["--mount", "type=bind,src=" + row["runtime"] + "/" + filename
                            + ",dst=/runtime/" + filename + ",readonly"]
            docker(*command, args.image, "serve" if row["service"] == "api" else "mcp-http",
                   "--port", str(row["port"]))
            deadline = time.monotonic() + 45
            with httpx.Client(trust_env=False, timeout=3) as client:
                while True:
                    try:
                        path = "/healthz" if row["service"] == "api" else "/mcp"
                        expected = 200 if row["service"] == "api" else 401
                        if client.get(f"http://127.0.0.1:{row['port']}" + path).status_code == expected:
                            break
                    except httpx.TransportError:
                        pass
                    if time.monotonic() > deadline:
                        raise RuntimeError("Candidate did not become healthy")
                    time.sleep(1)
            row["updated"] = True
            save(directory / "journal.private.json", journal)
        results = asyncio.run(check_clients())
        journal.update(status="PASS", clients=results)
        save(directory / "journal.private.json", journal)
        print(json.dumps({"status": "PASS", "updated_services": 4,
                          "real_rest_and_mcp": True, "source_hashes_match": True,
                          "inference_executed": False, "production_cluster_changed": False}))
    except BaseException:
        for name in reversed(changed):
            current = subprocess.run(["docker", "inspect", name], capture_output=True)
            if current.returncode == 0:
                docker("stop", "--time", "20", name)
                docker("rename", name, name + "-failed-" + stamp)
            docker("rename", journal["services"][name]["backup"], name)
            docker("start", name)
        journal.update(status="FAILED_ROLLED_BACK", restored_services=len(changed))
        save(directory / "journal.private.json", journal)
        raise


async def check_clients():
    results = {}
    for key, ports in [("source050", (18220, 18221)), ("source050-real", (18222, 18223))]:
        directory = ROOT / "local/e2e_real" / key
        state = json.loads((directory / "state.private.json").read_text())
        credentials = json.loads((directory / "app-runtime/credentials.private.json").read_text())
        headers = {"Authorization": "Bearer " + credentials["model-reader"]}
        base = "/v1/domains/" + state["domain"]["id"]
        path = "/documented-entities?limit=100" if key.endswith("real") else "/facts?state=any"
        with httpx.Client(base_url=f"http://127.0.0.1:{ports[0]}", trust_env=False, timeout=45) as client:
            assert client.get(base + path).status_code == 401
            assert client.get(base + path, headers={"Authorization": "Bearer " + credentials["other-domain"]}).status_code == 403
            assert client.get(base + path, headers={"Authorization": "Bearer " + credentials["source-denied"]}).json() == []
            rows = client.get(base + path, headers=headers)
            assert rows.status_code == 200 and rows.json()
            query = "pavimento" if key.endswith("real") else "telescópio"
            response = client.post(base + "/search", headers=headers,
                                   json={"query": query, "mode": "lexical"})
            assert response.status_code == 200 and response.json()
        async with httpx.AsyncClient(headers=headers, trust_env=False, follow_redirects=False,
                                     timeout=60) as http_client:
            async with streamable_http_client(f"http://127.0.0.1:{ports[1]}/mcp",
                                              http_client=http_client) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    names = {tool.name for tool in (await session.list_tools()).tools}
                    assert "search_domain_knowledge" in names and len(names) == 9
                    reply = await session.call_tool("search_domain_knowledge", {
                        "domain": state["domain"]["id"], "query": query, "mode": "lexical",
                    })
                    assert not reply.isError and reply.content
                    evidence = [json.loads(c.text) for c in reply.content if c.type == "text"]
                    assert evidence and all(item for item in evidence)
        results[key] = {"rest": "PASS", "mcp": "PASS", "tools": len(names),
                        "facts_or_proposals": len(rows.json()), "acl_denials": "PASS"}
    return results


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
