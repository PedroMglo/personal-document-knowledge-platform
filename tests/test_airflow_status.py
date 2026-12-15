"""Verify the admin API using an Airflow catalogue with no legacy job tables."""

import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psycopg
import pytest
from pdkp_ai.model_policy import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge.api import create_app
from knowledge.cli import migrate_registry
from knowledge.config import Registry
from knowledge.db import bootstrap_airflow
from knowledge.diagnostics import diagnose
from knowledge.serving import check_index_readiness

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("PDKP_RECOVERY_FIXTURE") != "yes", reason="Requires a disposable PostgreSQL cluster"),
]

ROOT = Path(__file__).resolve().parents[1]


def test_native_cli_bootstraps_and_diagnoses_new_airflow_databases(monkeypatch):
    source = os.environ["PDKP_RECOVERY_SOURCE_DSN"]
    control, domain = "pdkp_airflow_cli_control", "pdkp_airflow_cli_home"
    with psycopg.connect(source, autocommit=True) as db:
        for name in (control, domain):
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    control_dsn = make_conninfo(**{**conninfo_to_dict(source), "dbname": control})
    domain_dsn = make_conninfo(**{**conninfo_to_dict(source), "dbname": domain})
    monkeypatch.setenv("CONTROL_MIGRATION_URL", control_dsn)
    monkeypatch.setenv("CONTROL_DATABASE_URL", control_dsn)
    monkeypatch.setenv("PDKP_FIXTURE_HOME_DSN", domain_dsn)
    monkeypatch.delenv("KNOWLEDGE_OLLAMA_BASE", raising=False)
    monkeypatch.delenv("PAPERLESS_SYNC_TOKEN", raising=False)
    config = Registry.load(ROOT / "config/domains.example.yaml").model_dump()
    home = config["domains"][0] | {
        "database": domain, "dsn_env": "PDKP_FIXTURE_HOME_DSN", "migration_dsn_env": "PDKP_FIXTURE_HOME_DSN",
        "embedding": {"provider": "ollama", "model": EMBEDDING_MODEL, "revision": MODELS[EMBEDDING_MODEL],
                      "dimension": EMBEDDING_DIMENSIONS},
    }
    registry = Registry.model_validate(config | {"control_database": control, "domains": [home]})

    migrate_registry(registry)
    migrate_registry(registry)

    health = diagnose(registry)
    assert health["control"] == {"available": True, "database_matches": True}
    assert health["domains"]["home"]["available"] is True
    assert health["domains"]["home"]["index"] == {"chunks": 0, "embeddings": 0}
    with psycopg.connect(control_dsn) as db:
        assert db.execute("SELECT id,database_name FROM public.domains WHERE enabled").fetchall() == [
            ("home", domain),
        ]
        db.execute("CREATE ROLE cli_fixture_reader LOGIN")
        db.execute("GRANT SELECT ON public.domains,public.document_routes TO cli_fixture_reader")
    with psycopg.connect(domain_dsn) as db:
        db.execute("GRANT USAGE ON SCHEMA documents,search TO cli_fixture_reader")
        db.execute("GRANT SELECT ON documents.sources,documents.airflow_chunks,search.airflow_embeddings"
                   " TO cli_fixture_reader")
    monkeypatch.setenv("CONTROL_DATABASE_URL", make_conninfo(control_dsn, user="cli_fixture_reader"))
    monkeypatch.setenv("PDKP_FIXTURE_HOME_DSN", make_conninfo(domain_dsn, user="cli_fixture_reader"))
    check_index_readiness(registry)
    with psycopg.connect(control_dsn) as db:
        db.execute("UPDATE public.domains SET route_revision=route_revision+1 WHERE id='home'")
    with pytest.raises(ValueError, match="does not match the enabled Knowledge catalogue"):
        check_index_readiness(registry)
    with psycopg.connect(control_dsn) as db:
        db.execute("UPDATE public.domains SET route_revision=route_revision-1 WHERE id='home'")
    with psycopg.connect(domain_dsn) as db:
        db.execute("REVOKE SELECT ON search.airflow_embeddings FROM cli_fixture_reader")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        check_index_readiness(registry)


def test_admin_status_and_reindex_work_with_the_airflow_catalogue(tmp_path, monkeypatch):
    source = os.environ["PDKP_RECOVERY_SOURCE_DSN"]
    control, domain = "pdkp_airflow_status_control", "pdkp_airflow_status_home"
    with psycopg.connect(source, autocommit=True) as db:
        db.execute("CREATE DATABASE pdkp_airflow_status_control")
        db.execute("CREATE DATABASE pdkp_airflow_status_home")
    control_dsn = make_conninfo(**{**conninfo_to_dict(source), "dbname": control})
    domain_dsn = make_conninfo(**{**conninfo_to_dict(source), "dbname": domain})
    bootstrap_airflow(control_dsn, control, "control")
    bootstrap_airflow(domain_dsn, domain, "home")
    with psycopg.connect(control_dsn) as db:
        db.execute("""
            INSERT INTO domains(id,database_name,adapter,route_revision,configuration,enabled,last_paperless_scan_at,
                last_paperless_scan_load_id,last_paperless_scan_route_revision)
            VALUES ('home',%s,'home',1,'{}',true,'2026-12-14T06:00:00Z','home_fixture',1),
                   ('personal','personal_fixture','generic',1,'{}',true,'2026-12-14T06:10:00Z','personal_fixture',1);
        """, (domain,))
        db.execute("INSERT INTO document_routes(domain_id,paperless_id,state) VALUES ('home',11,'active')")
    with psycopg.connect(domain_dsn) as db:
        db.execute("""
            INSERT INTO documents.sources(paperless_id,title,indexed_profile,state)
            VALUES (11,'Fixture','paperless-archive-pages-ai-v1','active')
        """)
    registry = Registry.load(ROOT / "config/domains.example.yaml").model_dump()
    registry["domains"][0].update(database=domain, dsn_env="PDKP_FIXTURE_HOME_DSN")
    registry.update(control_database=control, control_dsn_env="PDKP_FIXTURE_CONTROL_DSN")
    identities = tmp_path / "identity.json"
    tokens = {"admin": "synthetic-airflow-status-admin", "reader": "synthetic-airflow-status-reader"}
    identities.write_text(json.dumps({"identities": [{
        "id": label, "domains": ["home"], "scopes": ["admin"] if label == "admin" else ["read"],
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(), "paperless_token_env": "PDKP_FIXTURE_UNUSED",
        "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    } for label, token in tokens.items()]}))
    identities.chmod(0o600)
    monkeypatch.setenv("KNOWLEDGE_IDENTITIES_FILE", str(identities))
    monkeypatch.setenv("PDKP_FIXTURE_CONTROL_DSN", control_dsn)
    monkeypatch.setenv("PDKP_FIXTURE_HOME_DSN", domain_dsn)
    monkeypatch.delenv("KNOWLEDGE_INDEX_ORCHESTRATOR", raising=False)
    webhook_token = "synthetic-airflow-status-webhook"
    monkeypatch.setenv("KNOWLEDGE_WEBHOOK_TOKEN", webhook_token)
    app = create_app(Registry.model_validate(registry))

    async def check():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            reader = {"Authorization": f"Bearer {tokens['reader']}"}
            admin = {"Authorization": f"Bearer {tokens['admin']}"}
            assert (await client.get("/v1/status", headers=reader)).status_code == 403
            status = (await client.get("/v1/status", headers=admin)).raise_for_status().json()
            assert status["orchestrator"] == "airflow"
            assert set(status) == {"orchestrator", "routes", "last_checks", "disk_free_bytes"}
            script = (await client.get("/app.js")).raise_for_status().text
            assert "pif_runs" not in script
            assert status["routes"] == [{"domain_id": "home", "state": "active", "count": 1}]
            assert status["last_checks"][0]["last_verified_at"] == "2026-12-14T06:00:00+00:00"
            assert [row["domain_id"] for row in status["last_checks"]] == ["home"]
            schema = (await client.get("/v1/openapi.json", headers=admin)).raise_for_status().json()
            review = schema["components"]["schemas"]["IndexedDocumentaryReview"]
            assert "index_batch_id" in review["required"]
            assert "pif_project" not in review["properties"]
            hint = {"paperless_document_id": 11}
            response = await client.post("/v1/hooks/paperless", headers=reader, json=hint)
            assert response.status_code == 401
            response = await client.post("/v1/hooks/paperless", json=hint,
                                         headers={"Authorization": f"Bearer {webhook_token}"})
            assert (response.status_code, response.json()) == (202, {"accepted": True})
            assert (await client.post("/v1/admin/reindex/personal/11", headers=admin)).status_code == 403
            response = await client.post("/v1/admin/reindex/home/11", headers=admin)
            assert response.raise_for_status().json() == {"state": "scheduled_for_next_reconciliation"}
            with psycopg.connect(control_dsn) as db:
                db.execute("UPDATE domains SET route_revision=2 WHERE id='home'")
            status = (await client.get("/v1/status", headers=admin)).raise_for_status().json()
            assert status["last_checks"] == [{"domain_id": "home", "last_verified_at": None}]

    asyncio.run(check())
    with psycopg.connect(control_dsn) as db:
        assert db.execute("SELECT paperless_id,processed_at FROM public.webhook_hints").fetchall() == [(11, None)]
    with psycopg.connect(domain_dsn) as db:
        assert db.execute("SELECT state,indexed_profile,reindex_nonce IS NOT NULL FROM documents.sources").fetchone() == (
            "pending", None, True,
        )
