"""Actual REST/MCP clients against the built image; private answers stay local."""

import asyncio
import json
import os
import time

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from knowledge.config import Domain
from knowledge.db import connection
from scripts.e2e_pif_prepare import save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.lab_env import ROOT

QUESTIONS = {
    "flooring": "Qual é o material e a referência do pavimento da cozinha indicados nas fontes?",
    "hot_water": "Que sistema de AQS e modelo de bomba de calor estão documentados?",
    "climate": "Qual é o modelo de ar condicionado documentado?",
    "windows": "Que sistema de caixilharias está documentado?",
    "energy": "Qual é a classe energética indicada na documentação?",
    "insulation": "Que materiais de isolamento são referidos nas fontes?",
    "maintenance": "Que recomendações de conservação constam da documentação?",
    "unknown_financial": "Qual é o IBAN do empréstimo bancário?",
}


def mcp_data(result):
    if result.structuredContent:
        return result.structuredContent.get("result", result.structuredContent)
    for block in result.content:
        if block.type == "text":
            return json.loads(block.text)
    raise RuntimeError("Missing MCP structured output")


def main():
    os.umask(0o077)
    state = json.loads(PRIVATE_STATE.read_text())
    run = json.loads((ROOT / "local/e2e_real/pif_real_run.private.json").read_text())
    assert run.get("activation", {}).get("activated") is True
    os.environ.update(state["environment"])
    with connection(Domain.model_validate(state["domain"]).dsn()) as conn:
        source = conn.execute(
            "SELECT activation_run_id FROM documents.sources WHERE paperless_id=%s AND state='active'",
            (state["prepared"]["paperless_id"],),
        ).fetchone()
    assert source and source["activation_run_id"]
    current_run = source["activation_run_id"]
    credentials = json.loads((ROOT / "local/e2e_real/app-runtime/credentials.private.json").read_text())
    domain = state["domain"]["id"]
    document_id = state["prepared"]["paperless_id"]
    base = f"/v1/domains/{domain}"
    result = {"real_corpus": True, "built_image": True, "pif_run_id": current_run, "answers": {}}
    path = ROOT / "local/e2e_real/consumption_real.private.json"
    if path.exists():
        save(path.with_name(path.name + f".{time.time_ns()}.previous"), json.loads(path.read_text()))

    def headers(name):
        return {"Authorization": "Bearer " + credentials[name]}

    with httpx.Client(base_url="http://127.0.0.1:18193", trust_env=False, timeout=330) as client:
        deadline = time.monotonic() + 15
        while True:
            try:
                if client.get("/healthz").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() >= deadline:
                raise RuntimeError("Built API startup deadline exceeded")
            time.sleep(0.1)
        assert client.get(base + "/documented-entities").status_code == 401
        assert (
            client.get(base + "/documented-entities", headers=headers("maintenance-reader")).status_code
            == 403
        )
        assert client.get(base + "/documented-entities", headers=headers("source-denied")).json() == []
        assert (
            client.get(base + f"/sources/{document_id}", headers=headers("source-denied")).status_code == 403
        )
        client.headers.update(headers("private-reviewer"))
        for mode in ["lexical", "semantic", "hybrid"]:
            response = client.post(base + "/search", json={"query": "pavimento", "mode": mode})
            response.raise_for_status()
            rows = response.json()
            assert rows and all(r["paperless_document_id"] == document_id and r["page"] >= 1 for r in rows)
        entities = client.get(base + "/documented-entities?limit=100").json()
        assert entities and all(row["extraction_run_id"] == current_run for row in entities)
        evidence = client.get(base + f"/sources/{document_id}")
        evidence.raise_for_status()
        assert len(evidence.json()["chunks"]) > 0
        result.update(
            source_acl=True,
            domain_isolation=True,
            search_modes=["lexical", "semantic", "hybrid"],
            entities_retrieved=len(entities),
        )
        save(path, result)
        for name, question in QUESTIONS.items():
            started = time.monotonic()
            response = client.post(base + "/answer", json={"question": question})
            payload = response.json()
            result["answers"][name] = {
                "http_status": response.status_code,
                "result": payload,
                "elapsed_seconds": time.monotonic() - started,
            }
            save(path, result)
            if response.status_code == 200:
                assert payload["physical_confirmation"] is False
                assert all(
                    c["paperless_document_id"] == document_id and c["page"] >= 1 for c in payload["citations"]
                )
                if name == "unknown_financial":
                    assert payload["status"] == "unknown" and payload["citations"] == []
            # Keep the complete evaluation, including fail-closed 503s, instead
            # of dropping the remaining cases after the first model failure.
            print(
                json.dumps(
                    {
                        "case": name,
                        "http_status": response.status_code,
                        "answer_state": payload.get("status"),
                        "citations": len(payload.get("citations", [])),
                    }
                ),
                flush=True,
            )

    async def mcp_probe():
        with httpx.Client(trust_env=False) as unauthenticated:
            assert unauthenticated.post("http://127.0.0.1:18194/mcp", json={}).status_code == 401
        async with httpx.AsyncClient(
            headers=headers("private-reviewer"), trust_env=False, timeout=330
        ) as transport:
            async with streamable_http_client("http://127.0.0.1:18194/mcp", http_client=transport) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert len(tools.tools) == 9
                    for tool, args in [
                        (
                            "search_domain_knowledge",
                            {"domain": domain, "query": "isolamento", "mode": "hybrid"},
                        ),
                        (
                            "get_documented_home_entities",
                            {"domain": domain, "kind": "material", "limit": 100},
                        ),
                        ("get_document_evidence", {"domain": domain, "paperless_document_id": document_id}),
                        (
                            "answer_domain_question",
                            {"domain": domain, "question": "Que isolamento está documentado nas fontes?"},
                        ),
                    ]:
                        response = await session.call_tool(tool, args)
                        result.setdefault("mcp", {})[tool] = {
                            "is_error": response.isError,
                            "result": None if response.isError else mcp_data(response),
                        }
                        save(path, result)
                    denied = await session.call_tool(
                        "search_domain_knowledge", {"domain": "home", "query": "pavimento"}
                    )
                    assert denied.isError
                    result["mcp_domain_denied"] = True
                    result["mcp_tools_discovered"] = len(tools.tools)

    asyncio.run(mcp_probe())
    save(path, result)
    assert set(result["answers"]) == set(QUESTIONS)
    assert all(row["http_status"] == 200 for row in result["answers"].values())
    assert all(not row["is_error"] for row in result["mcp"].values())
    print(
        json.dumps(
            {
                "real_rest_mcp_completed": True,
                "mcp_tools": result["mcp_tools_discovered"],
                "mcp_results": {name: not value["is_error"] for name, value in result["mcp"].items()},
                "private_evidence": path.name,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/consumption_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "consumption_error.private.json",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
