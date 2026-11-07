"""Real REST/MCP clients against the central pilot's isolated SQL projections.

Starts only two short-lived Knowledge gateways. It never starts a PIF engine,
uses production domain datasets, or prints generated document/answer content.
"""

import argparse
import asyncio
import hashlib
import json
import os
import re
import secrets
import subprocess
import time
from datetime import datetime, timedelta, timezone

import httpx
import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from knowledge.config import Registry
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_consumption import mcp_data
from scripts.lab_env import configure
from scripts.prepare_pif_central_pilot import BASE, DIRECTORY, STATE

API, MCP = 18360, 18361
NAMES = ["pdkp-central008-api", "pdkp-central008-mcp"]


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--case", choices=["synthetic", "final-real"], default="synthetic")
    args = parser.parse_args()
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", args.image)
    configure()
    state = json.loads(STATE.read_text())["domains"]
    for kind in state:
        assert json.loads((DIRECTORY / (kind + ".result.private.json")).read_text())["status"] == "PASS"
    real_case = args.case == "final-real"
    case_directory = DIRECTORY / "final-real" if real_case else DIRECTORY
    if real_case:
        assert json.loads((case_directory / "result.private.json").read_text())["status"] == "PASS"
        state["home"]["document_id"] = json.loads((case_directory / "state.private.json").read_text())["paperless_id"]
    result_path = case_directory / "clients.private.json"
    if result_path.exists() and json.loads(result_path.read_text()).get("status") == "PASS":
        print(json.dumps({"status": "ALREADY_PASSED", "new_inference": False}))
        return
    runtime = case_directory / "clients"
    runtime.mkdir(mode=0o700, exist_ok=True)
    registry = Registry.load().model_copy(update={"domains": [Registry.model_validate(
        json.loads((DIRECTORY / (kind + ".registry.private.json")).read_text())).domains[0] for kind in state]})
    (runtime / "domains.private.yaml").write_text(yaml.safe_dump(registry.model_dump()))
    credentials_path = runtime / "credentials.private.json"
    credentials = json.loads(credentials_path.read_text()) if credentials_path.exists() else {
        name: secrets.token_urlsafe(40) for name in ["home", "personal", "denied"]}
    save(credentials_path, credentials)
    environment = {registry.control_dsn_env: os.environ[registry.control_dsn_env],
                   "PAPERLESS_API_BASE": BASE, "PAPERLESS_PUBLIC_URL": BASE,
                   "KNOWLEDGE_OLLAMA_BASE": "http://127.0.0.1:11435"}
    identities = []
    for kind, current in state.items():
        environment[current["domain"]["dsn_env"]] = current["environment"][current["domain"]["dsn_env"]]
        source_env = current["prefix"] + "_SOURCE_TOKEN"
        environment[source_env] = current["source_token"]
        identities.append({"id": "pilot-" + kind, "token_sha256": hashlib.sha256(credentials[kind].encode()).hexdigest(),
            "domains": [current["domain"]["id"]], "scopes": ["read"], "paperless_token_env": source_env,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()})
    identities.append({"id": "pilot-denied", "token_sha256": hashlib.sha256(credentials["denied"].encode()).hexdigest(),
        "domains": [state["home"]["domain"]["id"]], "scopes": ["read"],
        "paperless_token_env": state["personal"]["prefix"] + "_SOURCE_TOKEN",
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()})
    save(runtime / "identities.private.json", {"identities": identities})
    save(runtime / "api.runtime.json", environment)
    save(runtime / "mcp.runtime.json", {"KNOWLEDGE_API_BASE": f"http://127.0.0.1:{API}"})

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True, timeout=120)
        if result.returncode:
            save(runtime / "docker-error.private.json", {"stdout": result.stdout.decode(errors="replace"),
                                                        "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Pilot gateway command failed; diagnostics remain private")
        return result.stdout

    existing = docker("ps", "-a", "--format", "{{.Names}}").decode().splitlines()
    assert not set(NAMES) & set(existing), "Preserve gateways from an interrupted observation for review"
    started = []
    results = {"status": "RUNNING", "image": args.image, "domains": {}}
    try:
        for name, port, command, file in [(NAMES[0], API, "serve", "api.runtime.json"),
                                           (NAMES[1], MCP, "mcp-http", "mcp.runtime.json")]:
            docker("run", "--rm", "--detach", "--name", name, "--network", "host", "--read-only", "--init",
                "--user", "1000:1000", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                "--pids-limit", "128", "--memory", "1g", "--tmpfs", "/tmp:rw,noexec,nosuid,size=128m",
                "--mount", f"type=bind,src={runtime / 'domains.private.yaml'},dst=/run/config/domains.yaml,readonly",
                "--mount", f"type=bind,src={runtime / 'identities.private.json'},dst=/run/config/identities.json,readonly",
                "--mount", f"type=bind,src={runtime / file},dst=/run/secrets/runtime.json,readonly",
                "--env", "KNOWLEDGE_CONFIG=/run/config/domains.yaml",
                "--env", "KNOWLEDGE_IDENTITIES_FILE=/run/config/identities.json",
                "--env", "KNOWLEDGE_RUNTIME_ENV_FILE=/run/secrets/runtime.json",
                args.image, command, "--port", str(port))
            started.append(name)
        with httpx.Client(trust_env=False, timeout=3) as client:
            for port, path, expected in [(API, "/healthz", 200), (MCP, "/mcp", 401)]:
                for _ in range(60):
                    try:
                        if client.get(f"http://127.0.0.1:{port}" + path).status_code == expected:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(1)
                else:
                    raise RuntimeError("Pilot gateways did not become ready")
        with httpx.Client(base_url=f"http://127.0.0.1:{API}", trust_env=False, timeout=330) as client:
            assert client.get("/v1/domains").status_code == 401
            for kind, current in state.items():
                if real_case and kind != "home":
                    continue
                base = "/v1/domains/" + current["domain"]["id"]
                headers = {"Authorization": "Bearer " + credentials[kind]}
                other = state["personal" if kind == "home" else "home"]["domain"]["id"]
                assert client.get("/v1/domains/" + other + "/facts", headers=headers).status_code == 403
                query = "pavimento" if kind == "home" else "telescópio"
                row = {"search_modes": {}, "cross_domain_denied": True}
                for mode in ["lexical", "semantic", "hybrid"]:
                    response = client.post(base + "/search", headers=headers, json={"query": query, "mode": mode})
                    response.raise_for_status()
                    hits = response.json()
                    assert hits and all(hit["paperless_document_id"] == current["document_id"]
                                        and isinstance(hit["page"], int) and 1 <= hit["page"] <= (83 if real_case else 1) for hit in hits)
                    row["search_modes"][mode] = len(hits)
                facts_path = "/documented-entities?limit=100" if kind == "home" else "/facts?state=any"
                facts = client.get(base + facts_path, headers=headers)
                facts.raise_for_status()
                assert facts.json()
                row["typed_entities_retrieved"] = len(facts.json())
                evidence = client.get(base + "/sources/" + str(current["document_id"]), headers=headers)
                evidence.raise_for_status()
                assert evidence.json()["chunks"]
                if kind == "home":
                    denied = {"Authorization": "Bearer " + credentials["denied"]}
                    assert client.post(base + "/search", headers=denied, json={"query": query, "mode": "hybrid"}).json() == []
                    assert client.get(base + "/sources/" + str(current["document_id"]), headers=denied).status_code == 403
                    row["live_source_acl_denied"] = True
                question = ("Que pavimentos estão documentados?" if real_case else
                            "Qual é a referência do pavimento da cozinha?" if kind == "home" else "Qual é o modelo documentado do telescópio?")
                response = client.post(base + "/answer", headers=headers, json={"question": question})
                response.raise_for_status()
                answer = response.json()
                save(runtime / (kind + ".answer.private.json"), answer)
                assert answer["status"] == "documented" and answer["physical_confirmation"] is False
                assert answer["inference"]["gpu_verified"] and answer["citations"]
                expected = "SYN-K240" if kind == "home" else "AstroQ720"
                if not real_case:
                    assert expected.lower() in answer["answer"].lower()
                assert all(citation["paperless_document_id"] == current["document_id"]
                           and 1 <= citation["page"] <= (83 if real_case else 1) for citation in answer["citations"])
                row.update(rest_answer="PASS", local_gpu=True, grounded_reference=True)
                results["domains"][kind] = row
                save(result_path, results)

        async def check_mcp():
            for kind, current in state.items():
                if real_case and kind != "home":
                    continue
                headers = {"Authorization": "Bearer " + credentials[kind]}
                async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=330) as transport:
                    async with streamable_http_client(f"http://127.0.0.1:{MCP}/mcp", http_client=transport) as streams:
                        async with ClientSession(streams[0], streams[1]) as session:
                            await session.initialize()
                            assert len((await session.list_tools()).tools) == 9
                            for name, parameters in [
                                ("search_domain_knowledge", {"domain": current["domain"]["id"], "query": "pavimento" if kind == "home" else "telescópio", "mode": "hybrid"}),
                                ("get_document_evidence", {"domain": current["domain"]["id"], "paperless_document_id": current["document_id"]}),
                                ("get_documented_home_entities", {"domain": current["domain"]["id"], "limit": 100}) if kind == "home" else
                                ("get_domain_documentary_facts", {"domain": current["domain"]["id"], "state": "any"}),
                            ]:
                                reply = await session.call_tool(name, parameters, read_timeout_seconds=timedelta(seconds=330))
                                assert not reply.isError and mcp_data(reply)
                            other = state["personal" if kind == "home" else "home"]["domain"]["id"]
                            denied = await session.call_tool("search_domain_knowledge", {"domain": other, "query": "documento"})
                            assert denied.isError
                            if real_case:
                                answer = await session.call_tool("answer_domain_question", {
                                    "domain": current["domain"]["id"], "question": "Que informação energética está documentada?"},
                                    read_timeout_seconds=timedelta(seconds=330))
                                assert not answer.isError
                                value = mcp_data(answer)
                                save(runtime / "home.mcp-answer.private.json", value)
                                assert value["status"] == "documented" and value["physical_confirmation"] is False
                                assert value["inference"]["gpu_verified"] and value["citations"]
                                assert all(c["paperless_document_id"] == current["document_id"] and 1 <= c["page"] <= 83 for c in value["citations"])
                                results["domains"][kind]["mcp_local_grounded_answer"] = True
                            results["domains"][kind].update(mcp_tools=9, mcp_queries=4 if real_case else 3, mcp_cross_domain_denied=True)
        asyncio.run(check_mcp())
        results.update(status="PASS", anonymous_denied=True, production_sources_or_permissions_changed=False)
        save(result_path, results)
        print(json.dumps(results), flush=True)
    finally:
        cleanup_errors = []
        for name in reversed(started):
            logs = subprocess.run(["docker", "logs", name], capture_output=True, timeout=20)
            (runtime / (name + ".log.private.txt")).write_bytes(logs.stdout + logs.stderr)
            try:
                docker("stop", "--time", "10", name)
            except BaseException:
                cleanup_errors.append(name)
        if cleanup_errors:
            save(runtime / "cleanup-required.private.json", {"containers": cleanup_errors})


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "clients-error.private.json", {"error_type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
