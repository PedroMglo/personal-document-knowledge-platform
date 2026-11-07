"""Prepare a synthetic single-page PIF integration using official operator APIs.

Creates one disposable database on the existing 55439 cluster. It does not read
the private corpus or modify the Paperless fixture. No PIF internals are edited.
"""

from __future__ import annotations

import dataclasses
import json
import os
import secrets
import subprocess
import sys
import tomllib
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from knowledge.adapters import adapter
from knowledge.config import Domain, Registry
from knowledge.db import connection, migrate
from knowledge.paperless import Paperless
from knowledge.pif_delivery import prepare_source
from knowledge.sync import register_domains
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT, configure

STATE = ROOT / "local/e2e_real/pif_synthetic.private.json"
PROJECT = "knowledge_synthetic_validation"
PIPELINE = "home-documents-synthetic"
MODEL_DIGEST = "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
EMBED_DIGEST = "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d"


def save(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    path.chmod(0o600)


def pif(*args):
    result = subprocess.run([sys.executable, "-m", "pif.cli", *args], capture_output=True, timeout=180)
    if result.returncode:
        save(
            ROOT / "local/e2e_real/pif_operator_error.private.json",
            {"operation": args[0], "returncode": result.returncode, "stdout": result.stdout.decode(errors="replace"), "stderr": result.stderr.decode(errors="replace")},
        )
        raise RuntimeError("Official PIF command failed: " + args[0])
    return json.loads(result.stdout)


def main():
    os.umask(0o077)
    configure()
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(tokens)
    fixtures = json.loads((ROOT / "local/paperless-fixtures.json").read_text())
    document_id = fixtures["documents"]["home"]
    paperless = Paperless("http://127.0.0.1:18080", tokens["PAPERLESS_READER_TOKEN"])
    try:
        document = paperless.get_document(document_id)
        tags = paperless.tags()
    finally:
        paperless.close()
    assert document and document.title == "Acceptance synthetic home" and document.raw["page_count"] == 1
    assert "sintético" in document.content.lower() and "QTZ-42" in document.content
    original = Registry.load()
    if STATE.exists():
        state = json.loads(STATE.read_text())
        os.environ.update(state["environment"])
        domain = Domain.model_validate(state["domain"])
    else:
        suffix = uuid4().hex[:8]
        database = "e2e_pif_home_" + suffix
        roles = {kind: database + "_" + kind for kind in ["owner", "runtime", "writer"]}
        passwords = {kind: secrets.token_urlsafe(36) for kind in roles}
        admin = conninfo_to_dict(LAB_ADMIN)
        assert admin["host"] == "127.0.0.1" and admin["port"] == "55439"
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            for kind, role in roles.items():
                conn.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(role), sql.Literal(passwords[kind])
                    )
                )
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(database), sql.Identifier(roles["owner"])
                )
            )
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
            for kind in ["runtime", "writer"]:
                conn.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(database), sql.Identifier(roles[kind])
                    )
                )
        with psycopg.connect(LAB_ADMIN.rsplit("/", 1)[0] + "/" + database) as conn:
            conn.execute("CREATE EXTENSION vector")
            conn.execute("CREATE EXTENSION pgcrypto")
        dsns = {
            kind: f"postgresql://{role}:{passwords[kind]}@127.0.0.1:55439/{database}"
            for kind, role in roles.items()
        }
        environment = {
            "PIF_TEST_DATABASE_URL": dsns["runtime"],
            "PIF_TEST_MIGRATION_URL": dsns["owner"],
            "PIF_HOME_SINK_DSN": dsns["writer"],
        }
        os.environ.update(environment)
        data = original.domain("home").model_dump()
        data.update(
            id=database,
            database=database,
            dsn_env="PIF_TEST_DATABASE_URL",
            migration_dsn_env="PIF_TEST_MIGRATION_URL",
        )
        data["embedding"].update(
            provider="ollama",
            model="qwen3-embedding:0.6b",
            revision=EMBED_DIGEST,
            dimension=1024,
            query_prefix="Instruct: Given a question in Portuguese, retrieve relevant passages from housing technical documents.\nQuery: ",
        )
        domain = Domain.model_validate(data)
        state = {
            "version": 1,
            "project": PROJECT,
            "pipeline": PIPELINE,
            "database": database,
            "roles": roles,
            "environment": environment,
            "domain": domain.model_dump(),
            "pif_code_version": "0.3.1",
        }
        save(STATE, state)
        migrate(domain.dsn(True), database, adapter("home").migrations())
        with connection(domain.dsn(True)) as conn:
            for schema in ["documents", "search", "ingestion", "audit", "core"]:
                conn.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(roles["runtime"])
                    )
                )
                conn.execute(
                    sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(roles["runtime"])
                    )
                )
                conn.execute(
                    sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(roles["runtime"])
                    )
                )
            conn.execute(
                sql.SQL("GRANT SELECT,INSERT,UPDATE ON public.pif_receipts TO {}").format(
                    sql.Identifier(roles["runtime"])
                )
            )
            conn.execute(
                sql.SQL("REVOKE UPDATE,DELETE ON audit.events FROM {}").format(
                    sql.Identifier(roles["runtime"])
                )
            )
            for schema in ["documents", "search", "ingestion", "core", "public"]:
                conn.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(roles["writer"])
                    )
                )
            tables = [
                "documents.chunks",
                "search.chunk_embeddings",
                "core.documented_rooms",
                "core.documented_materials",
                "core.documented_equipment",
                "core.documented_energy",
                "core.documented_maintenance",
                "core.documented_relations",
                "ingestion.ai_pending_entities",
            ]
            for table in tables:
                conn.execute(
                    sql.SQL("GRANT SELECT,INSERT,DELETE ON {} TO {}").format(
                        sql.Identifier(*table.split(".")), sql.Identifier(roles["writer"])
                    )
                )
            conn.execute(
                sql.SQL("GRANT SELECT ON search.embedding_models TO {}").format(
                    sql.Identifier(roles["writer"])
                )
            )
            conn.execute(
                sql.SQL("GRANT SELECT,INSERT,UPDATE ON public.pif_receipts TO {}").format(
                    sql.Identifier(roles["writer"])
                )
            )
    migrate(domain.dsn(True), domain.database, adapter("home").migrations())
    registry = original.model_copy(update={"domains": original.domains + [domain]})
    register_domains(registry)
    prepared = prepare_source(registry, domain, document)
    state["prepared"] = dataclasses.asdict(prepared)
    state["registry"] = registry.model_dump()
    state["environment"]["PIF_TEST_PAPERLESS_TOKEN"] = tokens["PAPERLESS_READER_TOKEN"]
    os.environ.update(state["environment"])
    schemas = json.loads((ROOT / "processors/home_ai/record-schemas.json").read_text())
    targets = []
    datasets = {}
    entity_tables = {
        "room": ("core", "documented_rooms"),
        "material": ("core", "documented_materials"),
        "equipment": ("core", "documented_equipment"),
        "energy": ("core", "documented_energy"),
        "maintenance": ("core", "documented_maintenance"),
        "relation": ("core", "documented_relations"),
        "proposal": ("ingestion", "ai_pending_entities"),
    }
    mappings = {
        key: key
        for key in [
            "record_type",
            "entity_id",
            "source_hash",
            "paperless_document_id",
            "physical_page",
            "evidence_quote",
            "evidence_start",
            "evidence_end",
            "validation_state",
            "documentary_status",
            "extraction_run_id",
            "model_revision",
            "payload",
        ]
    }
    mappings.update(source_id="document_source_id", source_revision="document_fingerprint")
    for name, schema, table, record_type, mapping, vector_columns in [
        (
            "chunks",
            "documents",
            "chunks",
            "home.chunk.v1",
            {
                "id": "id",
                "source_id": "document_source_id",
                "chunk_no": "chunk_no",
                "page_no": "page_no",
                "content": "content",
                "content_hash": "content_hash",
            },
            [],
        ),
        (
            "embeddings",
            "search",
            "chunk_embeddings",
            "home.embedding.v1",
            {"chunk_id": "chunk_id", "model_key": "model_key", "embedding": "embedding"},
            ["embedding"],
        ),
        *[
            (kind, schema, table, f"home.{kind}.v1", mappings, [])
            for kind, (schema, table) in entity_tables.items()
        ],
    ]:
        dataset = "home." + name
        datasets[dataset] = {
            "schema": schema,
            "table": table,
            "columns": list(mapping),
            "record_types": [record_type],
            "record_schemas": {record_type: schemas[record_type]},
            "vector_columns": vector_columns,
        }
        targets.append(
            {
                "id": name,
                "connection_ref": "ref:home_sink",
                "dataset_ref": dataset,
                "mode": "upsert",
                "mapping": mapping,
                "record_types": [record_type],
            }
        )
    name_to_tag = {name: identifier for identifier, name in tags.items()}
    connections = [
        {
            "ref": "ref:paperless_home",
            "driver": "paperless",
            "active": True,
            "secret_ref": "env:PIF_TEST_PAPERLESS_TOKEN",
            "config": {
                "url": "http://127.0.0.1:18080",
                "scope": "technical",
                "classification": "technical",
                "required_tags": [
                    name_to_tag[name] for name in [*domain.route.require_all_tags, domain.route.approval_tag]
                ],
                "blocked_tags": [name_to_tag[name] for name in ["Sensivel/Restrito", "Rever/Indexacao"]],
                "allowed_owners": domain.route.approved_owner_ids,
                "allowed_document_types": [document.raw["document_type"]],
            },
        },
        {
            "ref": "ref:local_llm",
            "driver": "llm",
            "active": True,
            "config": {
                "provider": "ollama",
                "endpoint": "http://127.0.0.1:11435",
                "model": "qwen3:8b",
                "model_digest": "sha256:" + MODEL_DIGEST,
                "require_gpu": True,
                "num_gpu": 999,
                "context_tokens": 8192,
                "max_output_tokens": 4096,
                "timeout_seconds": 1800,
                "max_records": 256,
            },
        },
        {
            "ref": "ref:local_embedding",
            "driver": "embedding",
            "active": True,
            "config": {
                "provider": "ollama",
                "endpoint": "http://127.0.0.1:11435",
                "model": "qwen3-embedding:0.6b",
                "model_digest": "sha256:" + EMBED_DIGEST,
                "dimensions": 1024,
                "require_gpu": True,
                "num_gpu": 999,
                "timeout_seconds": 300,
            },
        },
        {
            "ref": "ref:home_sink",
            "driver": "postgres",
            "active": True,
            "secret_ref": "env:PIF_HOME_SINK_DSN",
            "config": {"mode": "write", "datasets": datasets},
        },
    ]
    directory = ROOT / "local/e2e_real/pif-synthetic-config"
    directory.mkdir(mode=0o700, exist_ok=True)
    pif("project", "add", PROJECT)
    for connection_config in connections:
        connection_config.update(api_version="pif/connection/v1", kind="connection")
        path = directory / (connection_config["ref"].removeprefix("ref:") + ".json")
        save(path, connection_config)
        pif("connections", "add", str(path), "--project", PROJECT)
    version = tomllib.loads((ROOT / "processors/home_ai/pyproject.toml").read_text())["project"]["version"]
    wheel = ROOT / f"processors/home_ai/dist/pdkp_home_processors-{version}-py3-none-any.whl"
    for name in ["home-prepare", "home-ai", "home-embeddings"]:
        manifest = ROOT / f"processors/home_ai/dist/{name}.json"
        pif("processor", "publish", str(wheel), "--manifest", str(manifest), "--project", PROJECT)
        release = "knowledge." + name + "@" + version
        pif("processor", "approve", release, "--project", PROJECT)
        pif("processor", "deploy", release, "--project", PROJECT)
    token = (
        state.get("pif_token")
        or pif(
            "identity",
            "issue",
            "--name",
            "knowledge-synthetic-runner",
            "--project",
            PROJECT,
            *[
                arg
                for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"]
                for arg in ["--scope", scope]
            ],
            *[arg for connection_config in connections for arg in ["--connection", connection_config["ref"]]],
        )["token"]
    )
    state["pif_token"] = token
    pipeline = {
        "api_version": "pif/pipeline/v2",
        "kind": "pipeline",
        "project_id": PROJECT,
        "pipeline_id": PIPELINE,
        "revision": 1,
        "source": {"type": "paperless", "connection_ref": "ref:paperless_home"},
        "policy": {
            "default": "deny",
            "classification_scopes": ["technical"],
            "source_selectors": {"all": True},
        },
        "processors": [
            {
                "use": "knowledge.home-prepare@" + version,
                "with": {
                    "source_refs": {str(document.id): prepared.processor_reference()},
                    "single_page_only": True,
                },
            },
            {"use": "knowledge.home-ai@" + version, "with": {"provider_ref": "ref:local_llm", "field": "content"}},
            {
                "use": "knowledge.home-embeddings@" + version,
                "with": {"provider_ref": "ref:local_embedding", "field": "content"},
            },
        ],
        "targets": targets,
        "reprocessing": "snapshot",
    }
    save(directory / "pipeline.json", pipeline)
    state.update(
        pipeline_definition=pipeline,
        target_ids=[t["id"] for t in targets],
        processor_release="knowledge.home-ai@" + version,
        model_revision=MODEL_DIGEST,
    )
    save(STATE, state)
    print(
        json.dumps(
            {
                "status": "prepared",
                "synthetic_only": True,
                "database": state["database"],
                "approved_processors": 3,
                "typed_targets": len(targets),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        path = ROOT / "local/e2e_real/pif_prepare_error.private.json"
        save(path, {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(
            json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "private_evidence": path.name}),
            flush=True,
        )
        raise SystemExit(1)
