import json
import os

import psycopg
import pytest
from pdkp_ai.model_policy import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS
from psycopg import sql
from psycopg.conninfo import make_conninfo

from knowledge.catalogue import register_airflow_domains, register_domains, validate_airflow_registry
from knowledge.config import Registry
from knowledge.db import ROOT, bootstrap_airflow, migrate
from scripts import register_airflow_catalogue

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("PDKP_CUTOVER_FIXTURE") != "yes", reason="Disposable PostgreSQL required"),
]


def registry_config(database):
    models = {
        "provider": "ollama", "model": EMBEDDING_MODEL,
        "revision": MODELS[EMBEDDING_MODEL], "dimension": EMBEDDING_DIMENSIONS,
    }
    return {"control_database": database, "domains": [
        {
            "id": "home", "database": f"{database}_home", "adapter": "home",
            "dsn_env": "HOME_DSN", "migration_dsn_env": "HOME_MIGRATION_DSN",
            "route": {"require_all_tags": ["Casa"], "approved_owner_ids": [7]}, "embedding": models,
        },
        {
            "id": "personal", "database": f"{database}_personal", "adapter": "generic",
            "dsn_env": "PERSONAL_DSN", "migration_dsn_env": "PERSONAL_MIGRATION_DSN",
            "sensitivity": "restricted", "allow_restricted": True,
            "route": {"require_all_tags": ["Sensivel/Restrito"], "deny_any_tags": ["Rever/Indexacao"],
                      "approval_tag": "Pessoal/Aprovado", "approved_owner_ids": [7]},
            "embedding": models,
        },
    ]}


@pytest.mark.parametrize("layout", ["fresh", "upgraded"])
@pytest.mark.parametrize("personal_sensitivity", ["technical", "restricted"])
def test_native_registry_preserves_routes_and_rejects_stale_policy(
    tmp_path, monkeypatch, capsys, layout, personal_sensitivity,
):
    database = f"catalogue_airflow_{layout}_{personal_sensitivity}"
    admin = os.environ["PDKP_CUTOVER_DSN"]
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))
    dsn = make_conninfo(admin, dbname=database)
    desired = registry_config(database)
    if personal_sensitivity == "technical":
        desired["domains"][1].update(sensitivity="technical", allow_restricted=False,
                                     route={"require_all_tags": ["Pessoal"], "approved_owner_ids": [7]})
    if layout == "upgraded":
        migrate(dsn, database, sorted((ROOT / "db/control").glob("*.sql")))
        original = Registry.model_validate(desired).model_dump()
        original["domains"][0]["embedding"] = {"revision": "b" * 40}
        register_domains(Registry.model_validate(original), dsn=dsn)
        with pytest.raises(ValueError, match="increased route_revision"):
            register_airflow_domains(Registry.model_validate(desired), dsn)
        desired["domains"][0]["route_revision"] = 2
    else:
        bootstrap_airflow(dsn, database, "control")

    registry = Registry.model_validate(desired)
    path = tmp_path / "domains.json"
    path.write_text(registry.model_dump_json())
    monkeypatch.setenv("FIXTURE_CONTROL_OWNER_DSN", dsn)
    monkeypatch.setattr("sys.argv", ["register_airflow_catalogue", str(path), "--dsn-env", "FIXTURE_CONTROL_OWNER_DSN"])
    register_airflow_catalogue.main()
    assert json.loads(capsys.readouterr().out) == {"domains": ["home", "personal"]}

    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT configuration->>'sensitivity' FROM public.domains WHERE id='personal'").fetchone() == (
            personal_sensitivity,
        )
        conn.execute("INSERT INTO public.document_routes(domain_id,paperless_id,state) VALUES ('home',11,'active')")
        conn.execute("""
            UPDATE public.domains SET last_paperless_scan_at=now(),last_paperless_scan_load_id='observed',
                last_paperless_scan_route_revision=route_revision WHERE id='home'
        """)
        observed = conn.execute("SELECT updated_at,last_paperless_scan_at FROM public.domains WHERE id='home'").fetchone()
        history = conn.execute("SELECT * FROM public.knowledge_migrations ORDER BY name").fetchall()
    register_airflow_catalogue.main()
    capsys.readouterr()

    with psycopg.connect(dsn) as active:
        active.execute("SELECT pg_advisory_xact_lock(718206)")
        with pytest.raises(ValueError, match="active Knowledge publication"):
            register_airflow_domains(registry, dsn)
    omitted = Registry.model_validate({**desired, "domains": desired["domains"][:1]})
    with pytest.raises(ValueError, match="every enabled catalogue domain"):
        register_airflow_domains(omitted, dsn)
    wrong_database = registry.model_copy(update={"control_database": "another_catalogue"})
    with pytest.raises(ValueError, match="different Knowledge catalogue database"):
        register_airflow_domains(wrong_database, dsn)
    revised = registry.model_dump()
    one_too_soon = revised["domains"][0]
    one_too_soon["route"]["require_all_tags"].append("Outra")
    with pytest.raises(ValueError, match="increased route_revision"):
        register_airflow_domains(Registry.model_validate(revised), dsn)
    with psycopg.connect(dsn) as conn:
        assert conn.execute(
            "SELECT updated_at,last_paperless_scan_at FROM public.domains WHERE id='home'"
        ).fetchone() == observed

    one_too_soon["route_revision"] += 1
    revised["domains"][1]["route_revision"] += 1
    revised["domains"][1]["enabled"] = False
    assert register_airflow_domains(Registry.model_validate(revised), dsn) == {"domains": ["home", "personal"]}
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT domain_id,paperless_id,state FROM public.document_routes").fetchall() == [
            ("home", 11, "active"),
        ]
        assert conn.execute("""
            SELECT last_paperless_scan_load_id,last_paperless_scan_route_revision=route_revision,
                   configuration->'route'->'require_all_tags' FROM public.domains WHERE id='home'
        """).fetchone() == ("observed", False, ["Casa", "Outra"])
        assert conn.execute("SELECT enabled FROM public.domains WHERE id='personal'").fetchone() == (False,)
        assert conn.execute("SELECT * FROM public.knowledge_migrations ORDER BY name").fetchall() == history


def test_airflow_registration_rejects_restricted_home():
    config = registry_config("catalogue_airflow")
    personal = config["domains"][1]
    config["domains"][0].update(sensitivity=personal["sensitivity"], allow_restricted=True, route=personal["route"])
    with pytest.raises(ValueError, match="reviewed Airflow domains"):
        validate_airflow_registry(Registry.model_validate(config))
