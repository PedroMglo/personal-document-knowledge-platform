"""Actual generic REST/MCP and review clients; --prepare only writes private config."""

import argparse
import asyncio
import hashlib
import json
import os
import secrets
import time

import httpx
import yaml
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from knowledge.config import Registry
from knowledge.db import connection
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/generic-app-runtime"


def prepare(state):
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    registry = Registry.model_validate(state["registry"])
    registry.domains = [domain for domain in registry.domains if domain.sensitivity == "technical"]
    path = DIRECTORY / "domains.yaml"
    path.write_text(yaml.safe_dump(registry.model_dump(), allow_unicode=True))
    path.chmod(0o600)
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    runtime = {
        name: os.environ[name]
        for name in [
            registry.control_dsn_env,
            *[d.dsn_env for d in registry.domains],
            registry.paperless_api_env,
        ]
    }
    runtime.update(
        KNOWLEDGE_OLLAMA_BASE="http://127.0.0.1:11435",
        KNOWLEDGE_MODEL_PATH="/models/potion",
        PAPERLESS_GENERIC_QUERY_TOKEN=tokens["PAPERLESS_READER_TOKEN"],
        PAPERLESS_READER_TOKEN=tokens["PAPERLESS_READER_TOKEN"],
        PAPERLESS_OUTSIDER_TOKEN=tokens["PAPERLESS_OUTSIDER_TOKEN"],
        PAPERLESS_PUBLIC_URL="http://localhost:18080",
    )
    save(DIRECTORY / "api.runtime.json", runtime)
    save(DIRECTORY / "mcp.runtime.json", {"KNOWLEDGE_API_BASE": "http://127.0.0.1:18195"})
    path = DIRECTORY / "credentials.private.json"
    credentials = (
        json.loads(path.read_text())
        if path.exists()
        else {
            name: secrets.token_urlsafe(40)
            for name in ["generic-reviewer", "generic-reader", "source-denied", "home-only"]
        }
    )
    rows = []
    for name, token in credentials.items():
        rows.append(
            {
                "id": name,
                "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                "domains": ["home"] if name == "home-only" else [state["domain"]["id"]],
                "scopes": ["read", "review"] if name == "generic-reviewer" else ["read"],
                "paperless_token_env": "PAPERLESS_OUTSIDER_TOKEN"
                if name == "source-denied"
                else "PAPERLESS_GENERIC_QUERY_TOKEN",
                "expires_at": "2027-01-01T00:00:00Z",
            }
        )
    save(path, credentials)
    save(DIRECTORY / "identities.json", {"identities": rows})
    print(
        json.dumps(
            {
                "generic_runtime_prepared": True,
                "mcp_no_database_credentials": True,
                "api_no_private_domain_credentials": True,
            }
        )
    )


def test(state):
    credentials = json.loads((DIRECTORY / "credentials.private.json").read_text())
    domain = Registry.model_validate(state["registry"]).domain(state["domain"]["id"])
    base = f"/v1/domains/{domain.id}"

    def headers(name):
        return {"Authorization": "Bearer " + credentials[name]}

    with httpx.Client(base_url="http://127.0.0.1:18195", trust_env=False, timeout=180) as client:
        deadline = time.monotonic() + 15
        while True:
            try:
                if client.get("/healthz").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("Generic API startup deadline exceeded")
            time.sleep(0.1)
        assert client.get(base + "/facts").status_code == 401
        assert client.get(base + "/facts", headers=headers("home-only")).status_code == 403
        assert client.get(base + "/facts?state=any", headers=headers("source-denied")).json() == []
        rows = client.get(base + "/facts?state=any", headers=headers("generic-reader")).json()
        assert rows and all(
            row["evidence"]["page"] == 1 and row["physical_confirmation"] is False for row in rows
        )
        fact = next(row for row in rows if row["proposed_data"]["documentary_status"] == "documented")
        review_path = base + f"/proposals/{fact['id']}/review"
        assert (
            client.post(
                review_path, json={"decision": "confirm"}, headers=headers("generic-reader")
            ).status_code
            == 403
        )
        response = client.post(review_path, json={"decision": "confirm"}, headers=headers("generic-reviewer"))
        assert response.status_code == 200 and response.json()["physical_confirmation"] is False
        confirmed = client.get(base + "/facts", headers=headers("generic-reader")).json()
        assert fact["id"] in [row["id"] for row in confirmed]
        assert client.get(base + "/facts", headers=headers("source-denied")).json() == []
        response = client.post(
            base + "/answer",
            json={"question": "Que características do telescópio estão documentadas?"},
            headers=headers("generic-reader"),
        )
        response.raise_for_status()
        answer = response.json()
        assert answer["status"] == "documented" and answer["citations"]
        assert all(
            c["paperless_document_id"] == state["prepared"]["paperless_id"] for c in answer["citations"]
        )
        with connection(domain.dsn()) as conn:
            assert (
                conn.execute("SELECT state FROM ingestion.proposals WHERE id=%s", (fact["id"],)).fetchone()[
                    "state"
                ]
                == "proposed"
            )
            assert (
                conn.execute(
                    "SELECT count(*) AS n FROM ingestion.documentary_reviews WHERE proposal_id=%s AND decision='confirmed'",
                    (fact["id"],),
                ).fetchone()["n"]
                > 0
            )
            assert conn.execute("SELECT to_regnamespace('core') AS schema").fetchone()["schema"] is None
        result = {
            "generic_real_http": True,
            "review_scopes": True,
            "source_acl": True,
            "cross_domain_denied": True,
            "documentary_review_separate_from_pif": True,
            "local_rag": True,
            "citations": len(answer["citations"]),
            "no_house_schema_verified_by_sql": True,
        }
        save(ROOT / "local/e2e_real/generic_answer.private.json", answer)

    async def mcp():
        async with httpx.AsyncClient(
            headers=headers("generic-reader"), trust_env=False, timeout=180
        ) as transport:
            async with streamable_http_client("http://127.0.0.1:18196/mcp", http_client=transport) as (
                read,
                write,
                _,
            ):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    assert len((await session.list_tools()).tools) == 9
                    facts = await session.call_tool("get_domain_documentary_facts", {"domain": domain.id})
                    assert not facts.isError
                    wrong = await session.call_tool("get_home_inventory", {"domain": "home"})
                    assert wrong.isError
                    result["mcp_generic_facts"] = True
                    save(ROOT / "local/e2e_real/generic_mcp.private.json", facts.model_dump(mode="json"))

    asyncio.run(mcp())
    save(ROOT / "local/e2e_real/generic_clients.json", result)
    print(json.dumps(result))


def main():
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare", action="store_true")
    if parser.parse_args().prepare:
        prepare(state)
    else:
        test(state)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/generic_clients_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "generic_clients_error.private.json",
                }
            )
        )
        raise SystemExit(1)
