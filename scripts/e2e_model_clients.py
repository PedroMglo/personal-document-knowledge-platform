"""Actual authenticated REST/MCP and local RAG for a candidate's real projection.

--prepare emits per-service private configuration only. Docker startup is an
explicit operator step; this program never embeds privileged DSNs in MCP.
"""

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import time
from datetime import timedelta

import httpx
import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from knowledge.config import Domain, Registry
from scripts.e2e_model_document import CANDIDATES
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_consumption import QUESTIONS, mcp_data
from scripts.lab_env import ROOT, configure

PORTS = {"gemma4": (18210, 18211), "qwen3-vl": (18212, 18213)}


def prepare(key, state, directory):
    configure()
    domain = Domain.model_validate(state["domain"])
    registry = Registry.load().model_copy(update={"domains": [domain], "sync_token_env": "PAPERLESS_UNUSED_SYNC_TOKEN"})
    target = directory / "app-runtime"
    target.mkdir(mode=0o700, exist_ok=True)
    path = target / "domains.yaml"
    path.write_text(yaml.safe_dump(registry.model_dump(), allow_unicode=True))
    path.chmod(0o600)
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    runtime = {
        registry.control_dsn_env: os.environ[registry.control_dsn_env],
        domain.dsn_env: state["environment"][domain.dsn_env],
        registry.paperless_api_env: os.environ[registry.paperless_api_env],
        registry.paperless_public_env: "http://localhost:18080",
        "MODEL_DOCUMENT_QUERY_TOKEN": state["environment"][state["source_env"]],
        "PAPERLESS_OUTSIDER_TOKEN": tokens["PAPERLESS_OUTSIDER_TOKEN"],
        "KNOWLEDGE_OLLAMA_BASE": "http://127.0.0.1:11435",
        "E2E_CANDIDATE_OLLAMA_BASE": "http://127.0.0.1:11436",
    }
    assert not any("MIGRATION" in name or "SINK_DSN" in name or "ADMIN" in name for name in runtime)
    save(target / "api.runtime.json", runtime)
    save(target / "mcp.runtime.json", {"KNOWLEDGE_API_BASE": "http://127.0.0.1:" + str(PORTS[key][0])})
    credentials_path = target / "credentials.private.json"
    credentials = json.loads(credentials_path.read_text()) if credentials_path.exists() else {
        name: secrets.token_urlsafe(40) for name in ["model-reader", "source-denied", "other-domain"]
    }
    save(credentials_path, credentials)
    identities = []
    for name, token in credentials.items():
        identities.append({"id": name, "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                           "domains": ["home"] if name == "other-domain" else [domain.id], "scopes": ["read"],
                           "paperless_token_env": "PAPERLESS_OUTSIDER_TOKEN" if name == "source-denied" else "MODEL_DOCUMENT_QUERY_TOKEN",
                           "expires_at": "2027-01-01T00:00:00Z"})
    save(target / "identities.json", {"identities": identities})
    print(json.dumps({"model_runtime_prepared": key, "single_domain_api": True, "no_privileged_api_credentials": True,
                      "mcp_no_database_or_paperless_credentials": True}), flush=True)


def test(key, state, directory):
    domain = state["domain"]["id"]
    report = json.loads((directory / "result.private.json").read_text())
    assert report["activated"] and report["baseline_unchanged"]
    credentials = json.loads((directory / "app-runtime/credentials.private.json").read_text())
    api_port, mcp_port = PORTS[key]
    base = "/v1/domains/" + domain
    result = {"model": state["model"], "pif_run_id": report["pif_run_id"], "answers": {}}
    path = directory / "consumption.private.json"
    if path.exists():
        save(path.with_name(f"consumption.{time.time_ns()}.previous.private.json"), json.loads(path.read_text()))

    def headers(name):
        return {"Authorization": "Bearer " + credentials[name]}

    with httpx.Client(base_url="http://127.0.0.1:" + str(api_port), trust_env=False, timeout=330) as client:
        assert client.get(base + "/documented-entities").status_code == 401
        assert client.get(base + "/documented-entities", headers=headers("other-domain")).status_code == 403
        denied = client.get(base + "/documented-entities", headers=headers("source-denied"))
        assert denied.status_code == 200 and denied.json() == []
        client.headers.update(headers("model-reader"))
        assert client.get("/v1/domains/home/documented-entities").status_code == 403
        for mode in ["lexical", "semantic", "hybrid"]:
            response = client.post(base + "/search", json={"query": "pavimento", "mode": mode})
            response.raise_for_status()
            rows = response.json()
            assert rows and all(row["page"] >= 1 for row in rows)
        entities = client.get(base + "/documented-entities?limit=100")
        entities.raise_for_status()
        assert entities.json() and all(row["extraction_run_id"] == report["pif_run_id"] for row in entities.json())
        document_id = entities.json()[0]["paperless_document_id"]
        assert client.get(base + f"/sources/{document_id}", headers=headers("source-denied")).status_code == 403
        response = client.get(base + f"/sources/{document_id}")
        response.raise_for_status()
        # Evidence responses are deliberately bounded; SQL above verified all144.
        assert 0 < len(response.json()["chunks"]) <= report["after"]["chunks"]
        result.update(authenticated=True, source_acl=True, domain_isolation=True, source_pages=True,
                      entities_retrieved=len(entities.json()), search_modes=["lexical", "semantic", "hybrid"])
        for name, question in QUESTIONS.items():
            started = time.monotonic()
            response = client.post(base + "/answer", json={"question": question})
            payload = response.json()
            result["answers"][name] = {"http_status": response.status_code, "result": payload,
                                       "elapsed_seconds": time.monotonic() - started}
            save(path, result)
            if response.status_code == 200:
                assert payload["physical_confirmation"] is False
                assert all(row["paperless_document_id"] == document_id and row["page"] >= 1 for row in payload["citations"])
                assert payload["inference"]["model"] == state["model"] and payload["inference"]["gpu_verified"]
                if name == "unknown_financial":
                    assert payload["status"] == "unknown" and payload["citations"] == []
            print(json.dumps({"model": key, "case": name, "http_status": response.status_code,
                              "answer_state": payload.get("status"), "citations": len(payload.get("citations", []))}), flush=True)

    async def mcp():
        assert httpx.post(f"http://127.0.0.1:{mcp_port}/mcp", json={}, trust_env=False).status_code == 401
        async with httpx.AsyncClient(headers=headers("model-reader"), trust_env=False, timeout=330) as transport:
            async with streamable_http_client(f"http://127.0.0.1:{mcp_port}/mcp", http_client=transport) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert len((await session.list_tools()).tools) == 9
                    for tool, arguments in [
                        ("search_domain_knowledge", {"domain": domain, "query": "isolamento", "mode": "hybrid"}),
                        ("get_documented_home_entities", {"domain": domain, "kind": "material", "limit": 100}),
                        ("get_document_evidence", {"domain": domain, "paperless_document_id": document_id}),
                        ("answer_domain_question", {"domain": domain, "question": "Que isolamento está documentado nas fontes?"}),
                    ]:
                        response = await session.call_tool(tool, arguments, read_timeout_seconds=timedelta(seconds=330))
                        result.setdefault("mcp", {})[tool] = {"is_error": response.isError,
                                                              "result": None if response.isError else mcp_data(response)}
                        save(path, result)
                    response = await session.call_tool("search_domain_knowledge", {"domain": "home", "query": "pavimento"})
                    assert response.isError
        result.update(mcp_tools=9, mcp_other_domain_denied=True)

    asyncio.run(mcp())
    save(path, result)
    assert all(row["http_status"] == 200 for row in result["answers"].values()) and len(result["answers"]) == 8
    assert all(not row["is_error"] for row in result["mcp"].values())
    summary = {"model": state["model"], "pif_run_id": report["pif_run_id"], "rest_answers_200": 8,
               "unknown_has_no_citations": True, "mcp_tools": 9, "mcp_queries_passed": True,
               "source_acl": True, "cross_domain_denied": True, "local_gpu_rag": True,
               "human_semantic_validation": "PENDING", "production_default_changed": False}
    save(directory / "clients_summary.json", summary)
    print(json.dumps(summary), flush=True)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=list(CANDIDATES), required=True)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    directory = ROOT / "local/e2e_real/model-document" / args.model
    state = json.loads((directory / "state.private.json").read_text())
    if args.prepare:
        prepare(args.model, state, directory)
    else:
        test(args.model, state, directory)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "local/e2e_real/model-document/clients_error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
