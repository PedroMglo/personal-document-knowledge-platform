"""Explicit private-domain policy and a real isolated PostgreSQL/Paperless test.

This tests authorization, not AI extraction. Only the existing synthetic restricted
fixture is touched; no real document is read or reclassified.
"""

import hashlib
import json
import os
import secrets
import threading
import time
from uuid import uuid4

import httpx
import psycopg
import pytest
import uvicorn
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from knowledge.adapters import adapter
from knowledge.auth import Denied, Principal
from knowledge.config import Domain, Registry
from knowledge.db import connection, migrate
from knowledge.indexing import index_document
from knowledge.paperless import Document, Paperless, eligible
from knowledge.query import QueryService
from knowledge.sync import register_domains, set_route
from scripts.lab_env import ROOT, configure


def private_config():
    data = Registry.load("config/domains.example.yaml").domains[0].model_dump()
    data.update(
        id="private_test",
        database="private_test",
        adapter="generic",
        sensitivity="restricted",
        allow_restricted=True,
    )
    data["route"].update(
        require_all_tags=["KB/PrivateTest", "Sensivel/Restrito"],
        deny_any_tags=["Rever/Indexacao"],
        approval_tag="Indexacao/PrivadaAprovada",
    )
    return data


def test_restricted_domain_requires_explicit_approval_policy():
    data = private_config()
    domain = Domain.model_validate(data)
    document = Document(
        1,
        "Synthetic",
        "Synthetic",
        frozenset({"KB/PrivateTest", "Sensivel/Restrito", "Indexacao/PrivadaAprovada"}),
        1,
        "",
        {},
    )
    assert eligible(document, domain)
    for field, value in [("allow_restricted", False), ("sensitivity", "unknown")]:
        with pytest.raises(ValueError):
            Domain.model_validate({**data, field: value})
    for missing in ["KB/PrivateTest", "Sensivel/Restrito", "Indexacao/PrivadaAprovada"]:
        assert not eligible(
            Document(1, "Synthetic", "Synthetic", document.tags - {missing}, 1, "", {}), domain
        )
    technical = Registry.load("config/domains.example.yaml").domains[0]
    assert not eligible(
        Document(
            1,
            "Synthetic",
            "Synthetic",
            frozenset({"KB/Casa", "Indexacao/Aprovada", "Sensivel/Restrito"}),
            1,
            "",
            {},
        ),
        technical,
    )
    data["route"]["approval_tag"] = "Indexacao/Aprovada"
    with pytest.raises(ValueError):
        Domain.model_validate(data)


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("PDKP_LAB_DB") != "yes", reason="Requires existing isolated lab on 55439")
def test_private_generic_domain_sql_source_acl_and_isolation(tmp_path, monkeypatch):
    from scripts.lab_databases import LAB_ADMIN

    configure()
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(tokens)
    fixtures = json.loads((ROOT / "local/paperless-fixtures.json").read_text())
    document_id = fixtures["documents"]["sensitive"]
    real_imports = ROOT / "local/e2e_real/paperless_import.private.json"
    if real_imports.exists():
        assert document_id not in {
            row["paperless_id"] for row in json.loads(real_imports.read_text()).values()
        }
    admin = conninfo_to_dict(LAB_ADMIN)
    assert admin["host"] == "127.0.0.1" and admin["port"] == "55439"
    suffix = uuid4().hex[:10]
    database = "e2e_private_" + suffix
    owner = database + "_owner"
    runtime = database + "_runtime"
    owner_password = secrets.token_urlsafe(32)
    runtime_password = secrets.token_urlsafe(32)
    dsns = {
        owner: f"postgresql://{owner}:{owner_password}@127.0.0.1:55439/{database}",
        runtime: f"postgresql://{runtime}:{runtime_password}@127.0.0.1:55439/{database}",
    }
    original = Registry.load()
    # This QA cluster can already contain AI validation domains. A registry
    # replacement must preserve them during the test and in its cleanup.
    with connection(os.environ[original.control_dsn_env]) as conn:
        active = conn.execute("SELECT configuration FROM domains WHERE enabled=true").fetchall()
    known = {domain.id for domain in original.domains}
    original = original.model_copy(update={"domains": original.domains + [
        Domain.model_validate(row["configuration"]) for row in active
        if row["configuration"]["id"] not in known
    ]})
    tags_created = []
    previous_tags = None
    created_roles = []
    created_database = False
    server = None
    thread = None
    client = httpx.Client(
        base_url="http://127.0.0.1:18080",
        timeout=30,
        trust_env=False,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    )
    try:
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            for role, password in [(owner, owner_password), (runtime, runtime_password)]:
                conn.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(password)
                    )
                )
                created_roles.append(role)
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(database), sql.Identifier(owner))
            )
            created_database = True
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.Identifier(runtime)
                )
            )
        with psycopg.connect(LAB_ADMIN.rsplit("/", 1)[0] + "/" + database) as conn:
            conn.execute("CREATE EXTENSION vector")
        os.environ["PRIVATE_TEST_DATABASE_URL"] = dsns[runtime]
        os.environ["PRIVATE_TEST_MIGRATION_URL"] = dsns[owner]
        data = private_config()
        data.update(
            id=database,
            database=database,
            dsn_env="PRIVATE_TEST_DATABASE_URL",
            migration_dsn_env="PRIVATE_TEST_MIGRATION_URL",
        )
        tag_name = "KB/PrivateAcceptance_" + suffix
        approval_name = "Indexacao/PrivateAcceptance_" + suffix
        data["route"].update(
            require_all_tags=[tag_name, "Sensivel/Restrito"],
            approval_tag=approval_name,
            approved_owner_ids=original.domain("home").route.approved_owner_ids,
        )
        domain = Domain.model_validate(data)
        registry = original.model_copy(update={"domains": original.domains + [domain]})
        migrate(domain.dsn(True), database, adapter("generic").migrations())
        with connection(domain.dsn(True)) as conn:
            for schema in ["documents", "search", "ingestion", "audit"]:
                conn.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(runtime)
                    )
                )
                conn.execute(
                    sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(runtime)
                    )
                )
                conn.execute(
                    sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(runtime)
                    )
                )
            conn.execute(
                sql.SQL("REVOKE UPDATE,DELETE ON audit.events FROM {}").format(sql.Identifier(runtime))
            )
        register_domains(registry)
        response = client.get(f"/api/documents/{document_id}/")
        response.raise_for_status()
        assert response.json()["title"] == "Acceptance synthetic sensitive"
        assert "SEGREDO-SINTETICO-NAO-PESQUISAVEL" in response.json()["content"]
        previous_tags = response.json()["tags"]
        for name in [tag_name, approval_name]:
            response = client.post("/api/tags/", json={"name": name, "owner": None, "matching_algorithm": 0})
            response.raise_for_status()
            tags_created.append(response.json()["id"])
        client.patch(
            f"/api/documents/{document_id}/", json={"tags": previous_tags + tags_created}
        ).raise_for_status()
        paperless = Paperless("http://127.0.0.1:18080", tokens["PAPERLESS_READER_TOKEN"])
        try:
            document = paperless.get_document(document_id)
        finally:
            paperless.close()
        assert document and eligible(document, domain)
        index_document(domain, document)
        set_route(registry, domain, document_id, "active", document.fingerprint, document.metadata_revision)
        with connection(domain.dsn()) as conn:
            assert (
                conn.execute(
                    "SELECT sensitivity FROM documents.sources WHERE paperless_id=%s", (document_id,)
                ).fetchone()["sensitivity"]
                == "restricted"
            )
            assert conn.execute("SELECT count(*) AS n FROM search.chunk_embeddings").fetchone()["n"] > 0
        service = QueryService(
            registry,
            Principal("private-test", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_READER_TOKEN"),
        )
        rows = service.search(domain.id, "SEGREDO-SINTETICO-NAO-PESQUISAVEL", mode="lexical")
        assert rows and rows[0]["source"]["sensitivity"] == "restricted"
        no_source_acl = QueryService(
            registry,
            Principal(
                "outsider-test", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_OUTSIDER_TOKEN"
            ),
        )
        assert no_source_acl.search(domain.id, "SEGREDO-SINTETICO-NAO-PESQUISAVEL", mode="lexical") == []
        home_reader = QueryService(
            registry,
            Principal("home-only", frozenset({"home"}), frozenset({"read"}), "PAPERLESS_READER_TOKEN"),
        )
        with pytest.raises(Denied):
            home_reader.search(domain.id, "SEGREDO-SINTETICO-NAO-PESQUISAVEL")
        with pytest.raises(psycopg.OperationalError):
            with psycopg.connect(dsns[runtime].rsplit("/", 1)[0] + "/home_knowledge", connect_timeout=3):
                pass
        from knowledge.api import create_app

        private_token = secrets.token_urlsafe(40)
        home_token = secrets.token_urlsafe(40)
        outsider_token = secrets.token_urlsafe(40)
        identities = []
        for identity, token, domains, paperless_env in [
            ("private", private_token, [domain.id], "PAPERLESS_READER_TOKEN"),
            ("home", home_token, ["home"], "PAPERLESS_READER_TOKEN"),
            ("outsider", outsider_token, [domain.id], "PAPERLESS_OUTSIDER_TOKEN"),
        ]:
            identities.append(
                {
                    "id": identity,
                    "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "domains": domains,
                    "scopes": ["read"],
                    "expires_at": "2099-01-01T00:00:00Z",
                    "paperless_token_env": paperless_env,
                }
            )
        identity_file = tmp_path / "private-identities.json"
        identity_file.write_text(json.dumps({"identities": identities}))
        identity_file.chmod(0o600)
        monkeypatch.setenv("KNOWLEDGE_IDENTITIES_FILE", str(identity_file))
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(registry), host="127.0.0.1", port=18191, log_level="critical", access_log=False
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.05)
        assert server.started
        with httpx.Client(base_url="http://127.0.0.1:18191", timeout=20, trust_env=False) as rest:
            path = f"/v1/domains/{domain.id}/search"
            body = {"query": "SEGREDO-SINTETICO-NAO-PESQUISAVEL", "mode": "lexical"}
            assert rest.post(path, json=body).status_code == 401
            response = rest.post(path, json=body, headers={"Authorization": "Bearer " + private_token})
            assert response.status_code == 200 and response.json()[0]["source"]["sensitivity"] == "restricted"
            assert (
                rest.post(path, json=body, headers={"Authorization": "Bearer " + home_token}).status_code
                == 403
            )
            response = rest.post(path, json=body, headers={"Authorization": "Bearer " + outsider_token})
            assert response.status_code == 200 and response.json() == []
        client.patch(f"/api/documents/{document_id}/", json={"tags": previous_tags}).raise_for_status()
        assert service.search(domain.id, "SEGREDO-SINTETICO-NAO-PESQUISAVEL", mode="lexical") == []
    finally:
        if server is not None:
            server.should_exit = True
        if thread is not None:
            thread.join(timeout=10)
        if previous_tags is not None:
            client.patch(f"/api/documents/{document_id}/", json={"tags": previous_tags}).raise_for_status()
        for tag in tags_created:
            client.delete(f"/api/tags/{tag}/").raise_for_status()
        client.close()
        register_domains(original)
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            if created_database:
                assert database.startswith("e2e_private_")
                conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))
            for role in created_roles:
                conn.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
