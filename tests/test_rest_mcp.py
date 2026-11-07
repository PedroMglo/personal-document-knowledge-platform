"""Independent real HTTP + official MCP clients, no TestClient or mocked transport."""

import asyncio
import json
import os
import subprocess
import sys
import time

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from scripts.lab_env import ROOT, configure

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("PDKP_LAB_DB") != "yes", reason="Requires disposable lab"),
]


@pytest.fixture(scope="module")
def services():
    configure()
    os.environ.update(json.loads((ROOT / 'local/paperless.lab.json').read_text()))
    credentials = json.loads((ROOT / "local/credentials.lab.json").read_text())
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "src") + os.pathsep + str(ROOT),
        KNOWLEDGE_API_BASE="http://127.0.0.1:18085",
    )
    processes = []
    for command, port in [("serve", 18085), ("mcp-http", 18086)]:
        process = subprocess.Popen(
            [sys.executable, "-m", "knowledge.cli", command, "--port", str(port)],
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        processes.append(process)
    try:
        for port in [18085, 18086]:
            for _ in range(100):
                try:
                    httpx.get(f"http://127.0.0.1:{port}/healthz", timeout=0.2, trust_env=False)
                    break
                except httpx.HTTPError:
                    time.sleep(0.05)
            else:
                raise RuntimeError("Disposable service did not start")
        yield credentials, env
    finally:
        for process in processes:
            process.terminate()
        for process in processes:
            process.wait(timeout=10)


def test_rest_authorization_webhook_and_schema(services):
    credentials, _ = services
    with httpx.Client(base_url="http://127.0.0.1:18085", trust_env=False) as client:
        assert client.get("/v1/domains").status_code == 401
        assert client.get("/openapi.json").status_code == 404
        client.headers["Authorization"] = "Bearer " + credentials["home-reader"]
        assert [d["id"] for d in client.get("/v1/domains").json()] == ["home"]
        assert client.post("/v1/domains/sample/search", json={"query": "secret"}).status_code == 403
        assert (
            client.post(
                "/v1/search/federated", json={"domains": ["home", "sample"], "query": "secret"}
            ).status_code
            == 403
        )
        assert client.get("/v1/status").status_code == 403
        assert client.get("/v1/domains/home/proposals").status_code == 403
        assert client.post("/v1/hooks/paperless", json={"paperless_document_id": 1}).status_code == 401
        assert (
            client.post(
                "/v1/hooks/paperless",
                json={"paperless_document_id": 1},
                headers={"Authorization": "Bearer " + os.environ["KNOWLEDGE_WEBHOOK_TOKEN"]},
            ).status_code
            == 202
        )
        assert client.get("/v1/openapi.json").status_code == 200
        assert client.get("/v1/domains/home/documented-entities").status_code == 200
        assert client.get("/v1/domains/sample/documented-entities").status_code == 403
        assert (
            client.post("/v1/domains/home/answer", json={"question": "Pergunta sintética"}).status_code == 503
        )
        assert client.get("/").headers["content-security-policy"].startswith("default-src 'self'")


def test_mcp_stdio_scopes_and_no_sql(services):
    credentials, env = services

    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "knowledge.mcp_server"],
            env=dict(env, KNOWLEDGE_API_TOKEN=credentials["home-reader"]),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert len(tools) == 9
                assert {"get_documented_home_entities", "answer_domain_question"} <= {t.name for t in tools}
                assert all("sql" not in t.name for t in tools)
                domains = await session.call_tool("list_knowledge_domains", {})
                assert not domains.isError
                wrong = await session.call_tool(
                    "search_domain_knowledge", {"domain": "sample", "query": "secret"}
                )
                assert wrong.isError

    asyncio.run(run())


def test_mcp_http_authentication_and_discovery(services):
    credentials, _ = services
    assert httpx.post("http://127.0.0.1:18086/mcp", json={}, trust_env=False).status_code == 401

    async def run():
        async with httpx.AsyncClient(
            headers={"Authorization": "Bearer " + credentials["home-reader"]}, trust_env=False
        ) as transport:
            async with streamable_http_client("http://127.0.0.1:18086/mcp", http_client=transport) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    result = await session.call_tool("list_knowledge_domains", {})
                    assert not result.isError

    asyncio.run(run())
