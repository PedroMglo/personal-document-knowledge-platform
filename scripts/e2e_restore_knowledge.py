"""Verify restored private knowledge using fresh SELECT-only database roles."""

import argparse
import hashlib
import json
import os
import secrets

import psycopg
from psycopg import sql

from knowledge.auth import Principal
from knowledge.config import Registry
from knowledge.query import QueryService
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import DIRECTORY, admin_dsn
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import configure

STATE = DIRECTORY / "state.private.json"


def main():
    global DIRECTORY, STATE
    parser = argparse.ArgumentParser()
    parser.add_argument("--v2", action="store_true")
    parser.add_argument("--v3", action="store_true")
    args = parser.parse_args()
    version2 = args.v2 or args.v3
    if version2:
        DIRECTORY = DIRECTORY.with_name("restore_drill_v3" if args.v3 else "restore_drill_v2")
        STATE = DIRECTORY / "state.private.json"
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    original = json.loads((DIRECTORY / "verified/configuration/pif_real.private.json").read_text())
    registry = Registry.model_validate(original["registry"])
    combined = DIRECTORY / "verified/configuration/combined-registry.yaml"
    if combined.exists():
        import yaml

        registry = Registry.model_validate(yaml.safe_load(combined.read_text()))
    runtime = state.setdefault("reader_dsns", {})
    for name in state["original_databases"]:
        if name == "paperless":
            continue
        suffix = {"knowledge_control": "control", "home_knowledge": "home", "sample_knowledge": "sample"}.get(
            name, "private"
        )
        role = (
            state["reader_prefix"] + hashlib.sha256(name.encode()).hexdigest()[:8]
            if "reader_prefix" in state
            else "restore_20261101_reader_" + suffix
        )
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            existing = conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone()
            if name not in runtime:
                if existing:
                    raise RuntimeError("Refuse to take over an existing role")
                password = secrets.token_urlsafe(40)
                runtime[name] = (
                    f"postgresql://{role}:{password}@127.0.0.1:55439/{state['restored_databases'][name]}"
                )
                save(STATE, state)
            else:
                password = psycopg.conninfo.conninfo_to_dict(runtime[name])["password"]
            if not existing:
                conn.execute(
                    sql.SQL(
                        "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
                    ).format(sql.Identifier(role), sql.Literal(password))
                )
            conn.execute(
                sql.SQL("ALTER ROLE {} SET default_transaction_read_only=on").format(sql.Identifier(role))
            )
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(state["restored_databases"][name]), sql.Identifier(role)
                )
            )
        with psycopg.connect(admin_dsn(state["restored_databases"][name])) as conn:
            for (schema,) in conn.execute(
                "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'"
            ).fetchall():
                conn.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(role)
                    )
                )
                conn.execute(
                    sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(role)
                    )
                )
    os.environ.update(original["environment"])
    generic_path = DIRECTORY / "verified/configuration/generic_ai.private.json"
    generic = json.loads(generic_path.read_text()) if generic_path.exists() else None
    if generic:
        os.environ.update(generic["environment"])
    native_path = DIRECTORY / "verified/configuration/generic_native.private.json"
    native = json.loads(native_path.read_text()) if native_path.exists() else None
    if native:
        os.environ.update(native["environment"])
    models = {key: json.loads((DIRECTORY / "verified/configuration" / name).read_text())
              for key, name in state.get("model_states", {}).items()}
    for model in models.values():
        os.environ.update(model["environment"])
    for domain in registry.domains:
        name = domain.database
        domain.database = state["restored_databases"][name]
        if args.v3:
            # Restore transport references must be unique even if separate QA
            # service configurations originally reused an environment variable.
            domain.dsn_env = "RESTORE_DOMAIN_" + hashlib.sha256(name.encode()).hexdigest()[:12].upper()
        os.environ[domain.dsn_env] = runtime[name]
    os.environ[registry.control_dsn_env] = runtime["knowledge_control"]
    os.environ[registry.paperless_api_env] = "http://127.0.0.1:18090"
    os.environ[registry.paperless_public_env] = "http://localhost:18090"
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    os.environ["PAPERLESS_PRIVATE_READER_TOKEN"] = original["private_paperless_token"]
    domain = registry.domain(original["domain"]["id"])
    service = QueryService(
        registry,
        Principal(
            "restore-read-only", frozenset({domain.id}), frozenset({"read"}), "PAPERLESS_PRIVATE_READER_TOKEN"
        ),
    )
    for mode in ["lexical", "semantic", "hybrid"]:
        rows = service.search(domain.id, "pavimento", mode=mode)
        assert rows and all(
            row["paperless_document_id"] == original["prepared"]["paperless_id"] and row["page"] >= 1
            for row in rows
        )
    entities = service.documented_entities(domain.id, limit=100)
    expected_entities = (
        state["before_sql"][original["database"]]["core.documented_entities"] if version2 else 24
    )
    assert len(entities) == expected_entities
    result = json.loads((DIRECTORY / "result.private.json").read_text())
    result.update(
        knowledge_queries="PASS lexical/semantic/hybrid",
        private_typed_entities_restored=len(entities),
        restored_queries_use_select_only_roles=True,
    )
    if generic:
        from knowledge.adapters import adapter

        generic_domain = registry.domain(generic["domain"]["id"])
        generic_service = QueryService(
            registry,
            Principal(
                "restored-generic",
                frozenset({generic_domain.id}),
                frozenset({"read"}),
                "PAPERLESS_GENERIC_QUERY_TOKEN",
            ),
        )
        facts = adapter("generic").documentary_facts(generic_service, generic_domain, "any", 100, 0)
        expected_facts = state["before_sql"][generic["database"]]["ingestion.proposals"]
        assert len(facts) == expected_facts
        for mode in ["lexical", "semantic", "hybrid"]:
            assert generic_service.search(generic_domain.id, "telescópio", mode=mode)
        result["generic_facts_restored"] = len(facts)
        result["generic_search_modes_restored"] = True
    if native:
        native_domain = registry.domain(native["domain"]["id"])
        native_service = QueryService(registry, Principal("restored-native", frozenset({native_domain.id}),
                                      frozenset({"read"}), "PAPERLESS_GENERIC_QUERY_TOKEN"))
        from knowledge.adapters import adapter

        facts = adapter("generic").documentary_facts(native_service, native_domain, "any", 100, 0)
        assert len(facts) == state["before_sql"][native["database"]]["ingestion.proposals"]
        result["native_generic_facts_restored"] = len(facts)
    for key, model in models.items():
        model_domain = registry.domain(model["domain"]["id"])
        model_service = QueryService(registry, Principal("restore-model-" + key, frozenset({model_domain.id}),
                                     frozenset({"read"}), model["source_env"]))
        entities = model_service.documented_entities(model_domain.id, limit=100)
        assert len(entities) == state["before_sql"][model["database"]]["core.documented_entities"]
        for mode in ["lexical", "semantic", "hybrid"]:
            assert model_service.search(model_domain.id, "pavimento", mode=mode)
        result.setdefault("model_domains_restored", {})[key] = {"entities": len(entities), "three_search_modes": True}
    save(DIRECTORY / "result.private.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            DIRECTORY / "knowledge_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "knowledge_error.private.json",
                }
            )
        )
        raise SystemExit(1)
