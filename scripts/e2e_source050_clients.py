"""Real REST/MCP clients for the source-scoped PIF0.5 projections.

Preparation emits per-service secrets only. Docker startup is explicit and no
private answer/source text is printed. Inference uses the offline GPU relay.
"""

import argparse
import asyncio
import json
import os
from datetime import timedelta
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from scripts.e2e_model_clients import PORTS, prepare
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_consumption import QUESTIONS, mcp_data
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("--private", action="store_true")
    parser.add_argument("--prepare", action="store_true")
    parser.add_argument("--evidence-dir", type=Path, help="Keep a new observation separate from the baseline")
    parser.add_argument(
        "--mcp-only", action="store_true", help="Reuse already verified REST answers; test only MCP"
    )
    args = parser.parse_args()
    key = "source050-real" if args.private else "source050"
    directory = ROOT / "local/e2e_real" / key
    evidence_dir = args.evidence_dir or directory
    evidence_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    state = json.loads((directory / "state.private.json").read_text())
    state["source_env"] = state.get("source_env", "PIF050_SOURCE_TOKEN")
    PORTS[key] = (18222, 18223) if args.private else (18220, 18221)
    if args.prepare:
        prepare(key, state, directory)
        return
    report = json.loads((directory / "result.json").read_text())
    assert report["status"] == "PASS"
    credentials = json.loads((directory / "app-runtime/credentials.private.json").read_text())
    api, mcp = PORTS[key]
    base = "/v1/domains/" + state["domain"]["id"]
    headers = {"Authorization": "Bearer " + credentials["model-reader"]}
    denied = {"Authorization": "Bearer " + credentials["source-denied"]}
    other = {"Authorization": "Bearer " + credentials["other-domain"]}
    results = {"pif_version": "0.5.0", "run_id": report["run_id"], "answers": {}}
    if args.mcp_only:
        results = json.loads((evidence_dir / "clients.private.json").read_text())
        assert len(results["answers"]) == (8 if args.private else 3)
        assert all(row["http_status"] == 200 for row in results["answers"].values())
    else:
        with httpx.Client(base_url=f"http://127.0.0.1:{api}", trust_env=False, timeout=330) as client:
            route = "/documented-entities?limit=100" if args.private else "/facts?state=any"
            assert client.get(base + route).status_code == 401
            assert client.get(base + route, headers=other).status_code == 403
            assert client.get(base + route, headers=denied).json() == []
            assert client.get("/v1/domains/home/documented-entities", headers=headers).status_code == 403
            client.headers.update(headers)
            facts = client.get(base + route)
            facts.raise_for_status()
            assert len(facts.json()) == report["facts"]
            for mode in ["lexical", "semantic", "hybrid"]:
                response = client.post(
                    base + "/search",
                    json={"query": "pavimento" if args.private else "telescópio", "mode": mode},
                )
                response.raise_for_status()
                assert response.json() and all(row["page"] >= 1 for row in response.json())
            for identifier in state["documents"].values():
                evidence = client.get(base + f"/sources/{identifier}")
                evidence.raise_for_status()
                assert evidence.json()["chunks"]
                assert client.get(base + f"/sources/{identifier}", headers=denied).status_code == 403
            questions = (
                QUESTIONS
                if args.private
                else {
                    "telescope": "Qual é a referência documentada do telescópio?",
                    "bicycle": "Qual é a referência documentada da bicicleta?",
                    "unknown": "Qual é o saldo da conta bancária pessoal?",
                }
            )
            for name, question in questions.items():
                response = client.post(base + "/answer", json={"question": question})
                payload = response.json()
                results["answers"][name] = {"http_status": response.status_code, "result": payload}
                save(evidence_dir / "clients.private.json", results)
                assert response.status_code == 200
                assert payload["physical_confirmation"] is False and payload["inference"]["gpu_verified"]
                assert all(
                    row["paperless_document_id"] in state["documents"].values() and row["page"] >= 1
                    for row in payload["citations"]
                )
                if name in {"unknown", "unknown_financial"}:
                    assert payload["status"] == "unknown" and payload["citations"] == []
                print(
                    json.dumps(
                        {
                            "case": name,
                            "http_status": response.status_code,
                            "answer_state": payload.get("status"),
                            "citations": len(payload["citations"]),
                        }
                    ),
                    flush=True,
                )

    async def check_mcp():
        assert httpx.post(f"http://127.0.0.1:{mcp}/mcp", json={}, trust_env=False).status_code == 401
        async with httpx.AsyncClient(headers=headers, trust_env=False, timeout=330) as transport:
            async with streamable_http_client(f"http://127.0.0.1:{mcp}/mcp", http_client=transport) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert len((await session.list_tools()).tools) == 9
                    tools = [
                        (
                            "search_domain_knowledge",
                            {
                                "domain": state["domain"]["id"],
                                "query": "pavimento" if args.private else "telescópio",
                                "mode": "hybrid",
                            },
                        ),
                        (
                            "get_document_evidence",
                            {
                                "domain": state["domain"]["id"],
                                "paperless_document_id": next(iter(state["documents"].values())),
                            },
                        ),
                        ("get_documented_home_entities", {"domain": state["domain"]["id"], "limit": 100})
                        if args.private
                        else (
                            "get_domain_documentary_facts",
                            {"domain": state["domain"]["id"], "state": "any"},
                        ),
                        (
                            "answer_domain_question",
                            {
                                "domain": state["domain"]["id"],
                                "question": "Que isolamento está documentado?"
                                if args.private
                                else "Qual é a referência do telescópio?",
                            },
                        ),
                    ]
                    for name, parameters in tools:
                        result = await session.call_tool(
                            name, parameters, read_timeout_seconds=timedelta(seconds=330)
                        )
                        assert not result.isError
                        results.setdefault("mcp", {})[name] = mcp_data(result)
                        save(evidence_dir / "clients.private.json", results)
                    result = await session.call_tool(
                        "search_domain_knowledge", {"domain": "home", "query": "segredo"}
                    )
                    assert result.isError

    asyncio.run(check_mcp())
    summary = {
        "status": "PASS",
        "pif_version": "0.5.0",
        "run_id": report["run_id"],
        "rest_answers_200": len(results["answers"]),
        "mcp_tools": 9,
        "mcp_queries": 4,
        "anonymous_denied": True,
        "source_acl": True,
        "cross_domain_denied": True,
        "source_pages": True,
        "local_gpu_answers": True,
        "no_cloud_fallback": True,
    }
    save(evidence_dir / "clients_summary.json", summary)
    print(json.dumps(summary), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/source050-clients-error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}),
            flush=True,
        )
        raise SystemExit(1)
