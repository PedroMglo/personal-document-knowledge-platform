"""Real Paperless + OCR + PostgreSQL + local model + REST + official MCP client."""

import asyncio
import io
import json
import os
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import pytest
from jsonschema import validate
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from knowledge.config import Registry
from knowledge.contracts import PIFUnavailable
from knowledge.db import connection
from knowledge.paperless import SourceUnavailable
from knowledge.sync import reconcile
from scripts.add_room import register_room
from scripts.lab_env import ROOT, configure
from scripts.synthetic_documents import HOME_TEXT

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("PDKP_E2E") != "yes", reason="Requires actual imported Paperless fixtures and model"
    ),
]


@pytest.fixture(scope="module")
def platform():
    configure()
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(tokens)
    fixtures = json.loads((ROOT / "local/paperless-fixtures.json").read_text())
    credentials = json.loads((ROOT / "local/credentials.lab.json").read_text())
    registry = Registry.load()
    env = dict(
        os.environ,
        PYTHONPATH=str(ROOT / "src") + os.pathsep + str(ROOT),
        KNOWLEDGE_API_BASE="http://127.0.0.1:18087",
    )
    process = subprocess.Popen(
        [sys.executable, "-m", "knowledge.cli", "serve", "--port", "18087"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(100):
        try:
            if httpx.get(env["KNOWLEDGE_API_BASE"] + "/healthz", trust_env=False, timeout=0.3).is_success:
                break
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    admin = httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=30,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    )
    client = httpx.Client(
        base_url=env["KNOWLEDGE_API_BASE"],
        trust_env=False,
        timeout=60,
        headers={"Authorization": "Bearer " + credentials["reviewer"]},
    )
    try:
        yield registry, fixtures, credentials, client, admin, env
    finally:
        client.close()
        admin.close()
        process.terminate()
        process.wait(timeout=10)


def search(client, domain, query, mode="hybrid"):
    r = client.post(f"/v1/domains/{domain}/search", json={"query": query, "mode": mode})
    r.raise_for_status()
    return r.json()


def test_real_search_and_evaluation(platform):
    registry, fixtures, credentials, client, admin, env = platform
    result = reconcile(registry)
    assert result["status"] == "completed"
    assert reconcile(registry)["processed"] == 0
    ids = fixtures["documents"]
    # The raster-only input has no embedded text; OCR was done by real Paperless.
    scan = admin.get(f"/api/documents/{ids['scan']}/").json()["content"]
    assert "FORNO-PT-80" in scan and "elétric" in scan.lower()
    for mode in ["lexical", "semantic", "hybrid"]:
        rows = search(client, "home", "quartzo", mode)
        assert rows[0]["paperless_document_id"] == ids["home"]
        assert all(r["page"] is None and r["content_fingerprint"] for r in rows)
        validate(
            rows[0]["source"], json.loads((ROOT / "contracts/knowledge-source-v1.schema.json").read_text())
        )
        assert all(r["paperless_document_id"] not in [ids["sample"], ids["sensitive"]] for r in rows)
    assert not search(client, "home", "SEGREDO-SINTETICO-NAO-PESQUISAVEL", "lexical")
    assert search(client, "sample", "telescópio", "lexical")[0]["paperless_document_id"] == ids["sample"]
    evidence = client.get(f"/v1/domains/home/sources/{ids['home']}")
    evidence.raise_for_status()
    assert "quartzo" in evidence.json()["chunks"][0]["excerpt"]
    questions = [
        ("quartzo", "home"),
        ("QTZ-42", "home"),
        ("produtos abrasivos", "home"),
        ("pano húmido", "home"),
        ("Que detergente usar para higienizar a bancada?", "home"),
        ("FORNO-PT-80", "scan"),
        ("convecção", "scan"),
        ("36 meses", "scan"),
        ("ligações elétricas", "scan"),
        ("Como conservar o comprovativo de compra?", "scan"),
    ]
    metrics = {}
    for mode in ["lexical", "semantic", "hybrid"]:
        ranks = []
        latencies = []
        for question, expected in questions:
            start = time.monotonic()
            rows = search(client, "home", question, mode)
            latencies.append(time.monotonic() - start)
            found = next(
                (i for i, r in enumerate(rows, 1) if r["paperless_document_id"] == ids[expected]), None
            )
            ranks.append(found)
        metrics[mode] = {
            "recall_at_1": sum(r == 1 for r in ranks) / len(ranks),
            "recall_at_5": sum(r is not None and r <= 5 for r in ranks) / len(ranks),
            "mrr": sum(1 / r if r else 0 for r in ranks) / len(ranks),
            "mean_latency_seconds": sum(latencies) / len(latencies),
            "ranks": ranks,
        }
    (ROOT / "local/evaluation.json").write_text(
        json.dumps({"corpus": "2 synthetic home documents, 10 questions", "metrics": metrics}, indent=2)
    )
    assert metrics["hybrid"]["recall_at_5"] == 1

    async def mcp_read():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "knowledge.mcp_server"],
            env=dict(env, KNOWLEDGE_API_TOKEN=credentials["home-reader"]),
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(
                    "search_domain_knowledge", {"domain": "home", "query": "quartzo"}
                )
                assert not result.isError and "quartzo" in str(result.content)
                bad = await session.call_tool(
                    "get_document_evidence", {"domain": "home", "paperless_document_id": ids["sensitive"]}
                )
                assert bad.isError

    asyncio.run(mcp_read())


def test_real_inventory_review_and_lifecycle(platform):
    registry, fixtures, credentials, client, admin, env = platform
    ids = fixtures["documents"]
    tags = fixtures["tags"]
    users = fixtures["users"]
    home = registry.domain("home")
    with connection(home.dsn(True)) as conn:
        prop = conn.execute(
            "SELECT id FROM core.properties WHERE name='E2E synthetic apartment' LIMIT 1"
        ).fetchone()
        prop = (
            prop["id"]
            if prop
            else conn.execute(
                "INSERT INTO core.properties(name) VALUES('E2E synthetic apartment') RETURNING id"
            ).fetchone()["id"]
        )
        kitchen = register_room(conn, "cozinha_aceitacao", "Cozinha sintética", str(prop))
        living = register_room(conn, "sala_aceitacao", "Sala sintética", str(prop))
    r = client.post(
        "/v1/domains/home/assets",
        json={"room_id": str(kitchen), "name": "Bancada sintética", "category": "bancada"},
    )
    r.raise_for_status()
    asset = r.json()["id"]
    matches = client.get("/v1/domains/home/entities/search", params={"query": "bancada", "limit": 100})
    matches.raise_for_status()
    assert asset in [r["id"] for r in matches.json()]
    r = client.post(
        "/v1/domains/home/finishes",
        json={"room_id": str(kitchen), "location": "Ilha", "material_type": "quartzo"},
    )
    r.raise_for_status()
    finish = r.json()["id"]
    for kind, entity in [("asset", asset), ("finish", finish), ("room", str(kitchen))]:
        client.post(
            "/v1/domains/home/links",
            json={"paperless_document_id": ids["home"], "kind": kind, "entity_id": entity},
        ).raise_for_status()
    client.post(
        "/v1/domains/home/maintenance",
        json={
            "room_id": str(kitchen),
            "asset_id": asset,
            "description": "Limpeza sintética",
            "performed_on": "2026-10-30",
        },
    ).raise_for_status()
    client.post(f"/v1/domains/home/assets/{asset}/move", json={"room_id": str(living)}).raise_for_status()
    data = client.get("/v1/domains/home/inventory", params={"room": "sala_aceitacao"}).json()
    assert asset in [a["id"] for a in data["assets"]]
    assert client.get("/v1/domains/home/maintenance", params={"room": "cozinha_aceitacao"}).json()
    proposals = client.get("/v1/domains/home/proposals").json()
    material = next(
        p
        for p in proposals
        if p["evidence"]["paperless_document_id"] == ids["home"]
        and p["proposed_data"]["predicate"] == "material"
    )
    r = client.post(
        f"/v1/domains/home/proposals/{material['id']}/review", json={"decision": "confirm", "asset_id": asset}
    )
    r.raise_for_status()
    assert r.json()["state"] == "confirmed"
    rejected = next(p for p in proposals if p["proposed_data"]["predicate"] == "model")
    assert (
        client.post(
            f"/v1/domains/home/proposals/{rejected['id']}/review", json={"decision": "reject"}
        ).json()["state"]
        == "rejected"
    )

    def classify(names, viewers=None):
        body = {"tags": [tags[x] for x in names]}
        if viewers is not None:
            body["set_permissions"] = {
                "view": {"users": viewers, "groups": []},
                "change": {"users": [], "groups": []},
            }
        admin.patch(f"/api/documents/{ids['home']}/", json=body).raise_for_status()

    baseline = ["KB/Casa", "Indexacao/Aprovada"]
    try:
        # Two explicit authorized routes; revoke just home.
        classify(baseline + ["KB/Sintetico"])
        reconcile(registry)

        assert ids["home"] in [
            r["paperless_document_id"] for r in search(client, "sample", "quartzo", "lexical")
        ]
        classify(["KB/Sintetico", "Indexacao/Aprovada"])
        assert ids["home"] not in [
            r["paperless_document_id"] for r in search(client, "home", "quartzo", "lexical")
        ]
        reconcile(registry)
        assert ids["home"] in [
            r["paperless_document_id"] for r in search(client, "sample", "quartzo", "lexical")
        ]
        classify(baseline)
        reconcile(registry)
        # Per-user permission loss hides content even before reconciliation.
        classify(baseline, [users["kb-sync"]])
        assert ids["home"] not in [
            r["paperless_document_id"] for r in search(client, "home", "quartzo", "lexical")
        ]
        reconcile(registry)
        assert ids["home"] not in [
            r["paperless_document_id"] for r in search(client, "home", "quartzo", "lexical")
        ]
        classify(baseline, [users["kb-sync"], users["kb-reader"]])
        reconcile(registry)
        # A real new file version through the public API, not just an in-memory event.
        stream = io.BytesIO()
        pdf = canvas.Canvas(stream, pagesize=A4)
        pdf.setFont("Helvetica", 12)
        for i, line in enumerate(
            ["Synthetic version NOVAVERSAO-2026", "Material: granito", "Modelo: QTZ-43"]
        ):
            pdf.drawString(50, 780 - i * 30, line)
        pdf.save()
        r = admin.post(
            f"/api/documents/{ids['home']}/update_version/",
            files={"document": ("version2.pdf", stream.getvalue(), "application/pdf")},
        )
        r.raise_for_status()
        for _ in range(90):
            content = admin.get(f"/api/documents/{ids['home']}/").json()["content"]
            if "NOVAVERSAO-2026" in content:
                break
            time.sleep(1)
        else:
            pytest.fail("Real Paperless version upload did not complete")
        assert ids["home"] not in [
            r["paperless_document_id"] for r in search(client, "home", "quartzo", "lexical")
        ]
        classify(baseline)
        reconcile(registry)
        assert search(client, "home", "NOVAVERSAO-2026", "lexical")[0]["paperless_document_id"] == ids["home"]
        assert not search(client, "home", "quartzo", "lexical")
        p = next(
            p
            for p in client.get("/v1/domains/home/proposals").json()
            if p["proposed_data"].get("value") == "granito"
        )
        r = client.post(
            f"/v1/domains/home/proposals/{p['id']}/review", json={"decision": "confirm", "asset_id": asset}
        )
        r.raise_for_status()
        assert r.json()["state"] == "conflict"
        assert (
            client.post(
                f"/v1/domains/home/proposals/{p['id']}/review",
                json={"decision": "confirm", "asset_id": asset, "resolve_conflict": True},
            ).json()["state"]
            == "confirmed"
        )
        # Revocation keeps the adopted asset, but marks its provenance outdated.
        classify(["Rever/Indexacao"])
        reconcile(registry)
        with connection(home.dsn()) as conn:
            assert conn.execute("SELECT id FROM core.assets WHERE id=%s", (asset,)).fetchone()
            assert (
                conn.execute("SELECT state FROM core.facts WHERE entity_id=%s", (asset,)).fetchone()["state"]
                == "outdated"
            )
            assert (
                conn.execute(
                    "SELECT count(*) AS n FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id WHERE paperless_id=%s",
                    (ids["home"],),
                ).fetchone()["n"]
                == 0
            )
    finally:
        # Restore the synthetic human's OCR text/route for repeatable daily demos.
        admin.patch(f"/api/documents/{ids['home']}/", json={"content": HOME_TEXT}).raise_for_status()
        classify(baseline, [users["kb-sync"], users["kb-reader"]])
        reconcile(registry)


def test_real_delete_outage_and_pif_backlog(platform):
    registry, fixtures, credentials, client, admin, env = platform
    ids = fixtures["documents"]
    tags = fixtures["tags"]
    users = fixtures["users"]
    # A fresh synthetic PDF tests actual trash/removal with a missed webhook.
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, pagesize=A4)
    marker = "EFEMERO" + uuid4().hex[:12]
    pdf.drawString(50, 780, marker + " synthetic deletion acceptance")
    pdf.save()
    r = admin.post(
        "/api/documents/post_document/",
        data={"title": marker},
        files={"document": ("ephemeral.pdf", stream.getvalue(), "application/pdf")},
    )
    r.raise_for_status()
    task = r.json()
    doc_id = None
    for _ in range(90):
        tasks = admin.get("/api/tasks/", params={"task_id": task}).json()["results"]
        if tasks and tasks[0]["status"] == "success":
            doc_id = tasks[0]["result_data"]["document_id"]
            break
        time.sleep(1)
    assert doc_id
    owner = registry.domain("home").route.approved_owner_ids[0]
    admin.patch(
        f"/api/documents/{doc_id}/",
        json={
            "owner": owner,
            "tags": [tags["KB/Casa"], tags["Indexacao/Aprovada"]],
            "set_permissions": {
                "view": {"users": [users["kb-sync"], users["kb-reader"]], "groups": []},
                "change": {"users": [], "groups": []},
            },
        },
    ).raise_for_status()
    reconcile(registry)
    assert doc_id in [
        r["paperless_document_id"] for r in search(client, "home", "deletion acceptance", "lexical")
    ]
    admin.delete(f"/api/documents/{doc_id}/").raise_for_status()
    assert doc_id not in [
        r["paperless_document_id"] for r in search(client, "home", "deletion acceptance", "lexical")
    ]
    reconcile(registry)
    with connection(registry.domain("home").dsn()) as conn:
        assert (
            conn.execute("SELECT state FROM documents.sources WHERE paperless_id=%s", (doc_id,)).fetchone()[
                "state"
            ]
            == "revoked"
        )
        assert (
            conn.execute(
                "SELECT count(*) AS n FROM documents.chunks c JOIN documents.sources s ON c.source_id=s.id WHERE paperless_id=%s",
                (doc_id,),
            ).fetchone()["n"]
            == 0
        )
    assert client.get(f"/v1/domains/home/sources/{doc_id}").status_code == 403
    original_title = admin.get(f"/api/documents/{ids['home']}/").json()["title"]
    try:
        admin.patch(
            f"/api/documents/{ids['home']}/", json={"title": original_title + " pending PIF"}
        ).raise_for_status()
        with pytest.raises(PIFUnavailable):
            reconcile(registry, mode="pif")
        with connection(os.environ["CONTROL_DATABASE_URL"]) as conn:
            assert (
                conn.execute(
                    "SELECT count(*) AS n FROM outbox WHERE state='failed' AND error_code='PIFUnavailable'"
                ).fetchone()["n"]
                >= 1
            )
        assert ids["home"] not in [
            r["paperless_document_id"] for r in search(client, "home", "quartzo", "lexical")
        ]
    finally:
        admin.patch(f"/api/documents/{ids['home']}/", json={"title": original_title}).raise_for_status()
        reconcile(registry)
    # Real service loss, with no mutation to host networking or other projects.
    compose = ["docker", "compose", "-f", str(ROOT / "deploy/compose.lab.yaml")]
    private_env = ROOT / "local/lab.private.env"
    if private_env.exists():
        compose += ["--env-file", str(private_env)]
    subprocess.run(compose + ["stop", "paperless"], check=True, capture_output=True, timeout=60)
    try:
        r = client.post("/v1/domains/home/search", json={"query": "quartzo", "mode": "lexical"})
        assert r.status_code == 503
        with pytest.raises(SourceUnavailable):
            reconcile(registry)
    finally:
        subprocess.run(
            compose + ["up", "-d", "--wait", "--wait-timeout", "120", "paperless"],
            check=True,
            capture_output=True,
            timeout=180,
        )
    assert search(client, "home", "quartzo", "lexical")
    assert reconcile(registry)["status"] == "completed"
