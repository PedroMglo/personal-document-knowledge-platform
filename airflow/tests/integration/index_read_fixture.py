"""Serve a synthetic activated index over loopback REST and MCP stdio."""

import asyncio
import hashlib
import json
import os
import socket
import sys
import threading
import time
from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import httpx
import uvicorn
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pdkp_paperless import source_document, with_file_revision
from psycopg.conninfo import make_conninfo
from test_paperless_inventory_postgres import TAG_NAMES

from knowledge.api import create_app
from knowledge.config import Registry
from knowledge.embeddings import model_key


def check_read_paths(test, domains, control, text, quote):
    registry = Registry.model_validate({"control_dsn_env": "TEST_CONTROL_DSN", "control_database": control,
                                        "domains": domains})
    common = test.common
    connections = {domain["dsn_env"]: domain["database"] for domain in domains}
    connections["TEST_CONTROL_DSN"] = control
    variables = {name: make_conninfo(
        host=common["host"], port=common["port"], dbname=target, user=common["username"],
        password=common["password"], **common["query"],
    ) for name, target in connections.items()}
    identities = test.scratch / "identities.json"
    token = "synthetic-index-fixture-reviewer-token"
    identities.write_text(json.dumps({"identities": [{
        "id": "index-fixture-reviewer", "domains": ["home", "personal"], "scopes": ["read", "review"],
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(), "paperless_token_env": "TEST_SOURCE_ACL",
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    }]}))
    identities.chmod(0o600)
    variables.update(KNOWLEDGE_IDENTITIES_FILE=str(identities), TEST_SOURCE_ACL="synthetic-document-reader",
                     PAPERLESS_API_BASE="http://paperless.example.invalid", KNOWLEDGE_INDEX_ORCHESTRATOR="airflow")
    test.enterContext(patch.dict(os.environ, variables))

    class Reader:
        def __init__(self, base, bearer):
            test.assertEqual(bearer, "synthetic-document-reader")

        def close(self):
            pass

        def tags(self):
            return TAG_NAMES

        def get_document(self, document_id, tags):
            item = test.fixture.details.get(document_id)
            if item is None:
                return None
            metadata = {"has_archive_version": test.fixture.archives[document_id],
                        "original_checksum": item["versions"][0]["checksum"]}
            return source_document(with_file_revision(item, metadata), tags)

    test.enterContext(patch("knowledge.query.Paperless", Reader))
    listener = test.enterContext(socket.socket())
    listener.bind(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    server = uvicorn.Server(uvicorn.Config(create_app(registry), log_level="critical", access_log=False))
    worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    worker.start()

    def stop():
        server.should_exit = True
        worker.join(timeout=10)

    test.addCleanup(stop)
    deadline = time.monotonic() + 10
    while not server.started and worker.is_alive() and time.monotonic() < deadline:
        time.sleep(0.02)
    test.assertTrue(server.started)

    async def read_tool(name, arguments):
        params = StdioServerParameters(command=sys.executable, args=["-m", "knowledge.mcp_server"],
                                       env={**os.environ, "KNOWLEDGE_API_BASE": url, "KNOWLEDGE_API_TOKEN": token})
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(name, arguments)
            test.assertFalse(result.isError, result)
            if result.structuredContent is not None:
                return result.structuredContent["result"]
            test.assertTrue(all(item.type == "text" for item in result.content))
            values = [json.loads(item.text) for item in result.content]
            return values[0] if len(values) == 1 and isinstance(values[0], list) else values

    with httpx.Client(base_url=url, trust_env=False, headers={"Authorization": f"Bearer {token}"}) as client:
        home_path = "/v1/domains/home/documented-entities"
        home = client.get(home_path).raise_for_status().json()
        test.assertEqual(len(home), 1)
        test.assertEqual(home[0]["evidence_quote"], quote)
        test.assertEqual(len(asyncio.run(read_tool("get_documented_home_entities", {"domain": "home"}))), 1)
        review = client.post(f"{home_path}/{home[0]['entity_id']}/review", json={
            "record_type": home[0]["record_type"], "index_batch_id": home[0]["index_batch_id"],
            "decision": "documentary_confirmed",
        }).raise_for_status().json()
        test.assertEqual(review["decision"], "documentary_confirmed")
        test.assertEqual(client.get(home_path).raise_for_status().json()[0]["human_decision"], "documentary_confirmed")
        test.assertEqual(client.post("/v1/domains/home/search", json={"query": "Boreal", "mode": "lexical"})
                         .raise_for_status().json()[0]["excerpt"], text)
        home_database = next(domain["database"] for domain in domains if domain["id"] == "home")
        legacy_id = 41
        test.fixture.details[legacy_id] = test.fixture.document(legacy_id, [1, 2])
        test.fixture.archives[legacy_id] = True
        legacy_doc = Reader("http://paperless.example.invalid", "synthetic-document-reader").get_document(
            legacy_id, TAG_NAMES,
        )
        test.sql(home_database, """
            INSERT INTO documents.sources(paperless_id,title,sensitivity,state,content_fingerprint,metadata_revision,
                model_key,route_revision,paperless_version_id)
            VALUES (%s,%s,'technical','active',%s,%s,%s,1,%s)
        """, (legacy_id, legacy_doc.title, legacy_doc.fingerprint, legacy_doc.metadata_revision,
              model_key(registry.domain("home").embedding), legacy_id))
        test.sql(control, """
            INSERT INTO document_routes(domain_id,paperless_id,state,fingerprint,metadata_revision)
            VALUES ('home',%s,'active',%s,%s)
        """, (legacy_id, legacy_doc.fingerprint, legacy_doc.metadata_revision))
        test.assertEqual(client.get(f"/v1/domains/home/sources/{legacy_id}").status_code, 403)
        legacy_proposal = test.sql(home_database, """
            INSERT INTO ingestion.proposals(source_id,entity_kind,proposed_data,source_fingerprint)
            SELECT id,'asset_fact','{}',content_fingerprint FROM documents.sources WHERE paperless_id=1
            RETURNING id::text
        """)[0][0]
        proposals_path = "/v1/domains/home/proposals"
        test.assertEqual(client.get(proposals_path).raise_for_status().json(), [])
        test.assertEqual(client.post(f"{proposals_path}/{legacy_proposal}/review",
                                     json={"decision": "reject"}).status_code, 403)

        facts_path = "/v1/domains/personal/facts"
        fact = client.get(facts_path).raise_for_status().json()[0]
        test.assertEqual(fact["reviewed_by"], "reviewer-personal")
        test.assertEqual(fact["state"], "confirmed")
        test.assertEqual(fact["evidence"]["page"], 1)
        review_path = f"/v1/domains/personal/proposals/{fact['id']}/review"
        test.assertEqual(client.post(review_path, json={"decision": "confirm"}).status_code, 403)
        test.assertEqual(client.post(review_path, json={
            "decision": "confirm", "index_batch_id": str(uuid4()),
        }).status_code, 403)
        test.assertEqual(client.post(review_path, json={
            "decision": "confirm", "index_batch_id": fact["index_batch_id"],
        }).raise_for_status().json()["state"], "confirmed")
        test.assertEqual(client.get(facts_path).raise_for_status().json()[0]["state"], "confirmed")
        test.assertEqual(len(asyncio.run(read_tool("get_domain_documentary_facts", {"domain": "personal"}))), 1)

        # The disposable databases retain the old rows under different names.
        # Production still needs those rows until the cutover evidence is complete.
        for domain in domains:
            test.sql(domain["database"], """
                ALTER VIEW documents.readable_chunks RENAME TO pre_airflow_chunks;
                ALTER VIEW search.readable_embeddings RENAME TO pre_airflow_embeddings;
                ALTER TABLE ingestion.proposals RENAME TO pre_airflow_proposals;
                ALTER TABLE ingestion.documentary_reviews RENAME TO pre_airflow_reviews;
            """)
        test.sql(home_database, "ALTER TABLE core.documented_entities RENAME TO pre_airflow_entities")
        test.assertEqual(client.get(home_path).raise_for_status().json()[0]["human_decision"], "documentary_confirmed")
        test.assertEqual(client.get(facts_path).raise_for_status().json()[0]["state"], "confirmed")
        test.assertEqual(client.get("/v1/domains/home/sources/1").raise_for_status().json()["chunks"][0]["excerpt"], text)
        test.assertEqual(client.post("/v1/domains/home/search", json={"query": "Boreal", "mode": "lexical"})
                         .raise_for_status().json()[0]["excerpt"], text)

        test.sql(control, "UPDATE document_routes SET index_batch_id=%s WHERE domain_id='home'", (str(uuid4()),))
        test.assertEqual(client.get(home_path).raise_for_status().json(), [])
        test.sql(control, "UPDATE document_routes SET index_batch_id=%s WHERE domain_id='home'",
                 (home[0]["index_batch_id"],))
        test.fixture.details.pop(1)
        test.assertEqual(client.get("/v1/domains/home/sources/1").status_code, 403)
        test.assertEqual(asyncio.run(read_tool("get_documented_home_entities", {"domain": "home"})), [])
        test.assertEqual(len(client.get(facts_path).raise_for_status().json()), 1)
