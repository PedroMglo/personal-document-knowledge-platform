"""Configure a generic AI domain on the existing project PG server, via PIF."""

import argparse
import copy
import dataclasses
import json
import os
import secrets
import tomllib
from uuid import uuid4

import psycopg
from psycopg import sql

from knowledge.adapters import adapter
from knowledge.config import Domain, LocalLLMConfig, Registry
from knowledge.db import connection, migrate
from knowledge.paperless import Paperless
from knowledge.pif_delivery import prepare_source
from knowledge.sync import register_domains
from scripts.e2e_pif_prepare import EMBED_DIGEST, MODEL_DIGEST, pif, save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT, configure
from scripts.qa_guard import require_legacy_archive_available

STATE = ROOT / "local/e2e_real/generic_ai.private.json"
PROJECT = "knowledge_generic_validation"
PROCESSOR_VERSION = tomllib.loads((ROOT / "processors/document_ai/pyproject.toml").read_text())["project"]["version"]


def main():
    require_legacy_archive_available(ROOT)
    global STATE, PROJECT
    parser = argparse.ArgumentParser()
    parser.add_argument("--original-pages", action="store_true")
    parser.add_argument("--document-id", type=int)
    parser.add_argument("--isolated-name", choices=["generic_native"])
    options = parser.parse_args()
    if options.isolated_name:
        STATE = ROOT / f"local/e2e_real/{options.isolated_name}.private.json"
        PROJECT = "knowledge_" + options.isolated_name + "_validation"
    if options.original_pages and (not options.isolated_name or not options.document_id):
        raise ValueError("Original-page QA requires a separate state/project and explicit synthetic fixture")
    configure()
    os.umask(0o077)
    archive_tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(archive_tokens)
    fixtures = json.loads((ROOT / "local/paperless-fixtures.json").read_text())
    private = json.loads(PRIVATE_STATE.read_text())
    original = Registry.load()
    source = Paperless("http://127.0.0.1:18080", archive_tokens["PAPERLESS_READER_TOKEN"])
    try:
        document = source.get_document(options.document_id or fixtures["documents"]["sample"])
        tag_map = {name: identifier for identifier, name in source.tags().items()}
    finally:
        source.close()
    if options.original_pages:
        assert document and document.title.startswith("Acceptance synthetic native ")
        assert document.raw["page_count"] == 2 and "telescópio" in document.content.lower()
    else:
        assert document and document.title == "Acceptance synthetic sample" and document.raw["page_count"] == 1
        assert "telescópio" in document.content.lower()
    if STATE.exists():
        state = json.loads(STATE.read_text())
    else:
        database = "e2e_generic_" + uuid4().hex[:8]
        roles = {kind: database + "_" + kind for kind in ["owner", "runtime", "writer"]}
        passwords = {kind: secrets.token_urlsafe(36) for kind in roles}
        params = psycopg.conninfo.conninfo_to_dict(LAB_ADMIN)
        assert params["host"] == "127.0.0.1" and params["port"] == "55439"
        environment = {
            "PIF_GENERIC_DATABASE_URL": f"postgresql://{roles['runtime']}:{passwords['runtime']}@127.0.0.1:55439/{database}",
            "PIF_GENERIC_MIGRATION_URL": f"postgresql://{roles['owner']}:{passwords['owner']}@127.0.0.1:55439/{database}",
            "PIF_GENERIC_SINK_DSN": f"postgresql://{roles['writer']}:{passwords['writer']}@127.0.0.1:55439/{database}",
        }
        state = {"database": database, "roles": roles, "environment": environment, "project": PROJECT}
        save(STATE, state)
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
        params["dbname"] = database
        with psycopg.connect(psycopg.conninfo.make_conninfo(**params)) as conn:
            conn.execute("CREATE EXTENSION vector")
            conn.execute("CREATE EXTENSION pgcrypto")
    environment = state["environment"]
    environment["PIF_GENERIC_PAPERLESS_TOKEN"] = archive_tokens["PAPERLESS_READER_TOKEN"]
    environment["PAPERLESS_GENERIC_QUERY_TOKEN"] = archive_tokens["PAPERLESS_READER_TOKEN"]
    os.environ.update(environment)
    data = copy.deepcopy(original.domain("sample").model_dump())
    data.update(
        id=state["database"],
        database=state["database"],
        dsn_env="PIF_GENERIC_DATABASE_URL",
        migration_dsn_env="PIF_GENERIC_MIGRATION_URL",
        processing_profile="paperless-original-pages-ai-v1" if options.original_pages else "paperless-single-page-ai-v1",
    )
    data["embedding"].update(
        provider="ollama",
        model="qwen3-embedding:0.6b",
        revision=EMBED_DIGEST,
        dimension=1024,
        query_prefix="Instruct: Given a question in Portuguese, retrieve relevant passages from the personal document archive.\nQuery: ",
    )
    data["answer_model"] = LocalLLMConfig(model="qwen3:8b", revision=MODEL_DIGEST).model_dump()
    domain = Domain.model_validate(data)
    migrate(domain.dsn(True), domain.database, adapter("generic").migrations())
    with connection(domain.dsn(True)) as conn:
        for schema in ["documents", "search", "ingestion", "audit", "public"]:
            conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(schema)))
            conn.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier(schema), sql.Identifier(state["roles"]["runtime"])
                )
            )
            conn.execute(
                sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
                    sql.Identifier(schema), sql.Identifier(state["roles"]["runtime"])
                )
            )
            conn.execute(
                sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
                    sql.Identifier(schema), sql.Identifier(state["roles"]["runtime"])
                )
            )
        conn.execute(
            sql.SQL("REVOKE UPDATE,DELETE ON audit.events FROM {}").format(
                sql.Identifier(state["roles"]["runtime"])
            )
        )
        conn.execute(
            sql.SQL("REVOKE ALL ON public.knowledge_migrations FROM {}").format(
                sql.Identifier(state["roles"]["runtime"])
            )
        )
        for schema in ["documents", "search", "ingestion", "public"]:
            conn.execute(
                sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                    sql.Identifier(schema), sql.Identifier(state["roles"]["writer"])
                )
            )
        for table in ["documents.chunks", "search.chunk_embeddings", "ingestion.proposals"]:
            conn.execute(
                sql.SQL("GRANT SELECT,INSERT,DELETE ON {} TO {}").format(
                    sql.Identifier(*table.split(".")), sql.Identifier(state["roles"]["writer"])
                )
            )
        conn.execute(
            sql.SQL("GRANT SELECT ON search.embedding_models TO {}").format(
                sql.Identifier(state["roles"]["writer"])
            )
        )
        conn.execute(
            sql.SQL("GRANT SELECT,INSERT,UPDATE ON public.pif_receipts TO {}").format(
                sql.Identifier(state["roles"]["writer"])
            )
        )
    registry = original.model_copy(
        update={"domains": original.domains + [Domain.model_validate(private["domain"]), domain]}
    )
    # Onboarding this isolated QA domain must not disable another live QA domain
    # merely because its private configuration was created by a different test.
    with connection(os.environ[registry.control_dsn_env]) as conn:
        active = conn.execute("SELECT configuration FROM domains WHERE enabled=true").fetchall()
    known = {item.id for item in registry.domains}
    registry = registry.model_copy(update={"domains": registry.domains + [
        Domain.model_validate(row["configuration"]) for row in active
        if row["configuration"]["id"] not in known
    ]})
    register_domains(registry)
    prepared = prepare_source(registry, domain, document)
    schemas = json.loads((ROOT / "processors/document_ai/record-schemas.json").read_text())
    definitions = [
        (
            "chunks",
            "documents",
            "chunks",
            "document.chunk.v1",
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
            "document.embedding.v1",
            {"chunk_id": "chunk_id", "model_key": "model_key", "embedding": "embedding"},
            ["embedding"],
        ),
        (
            "facts",
            "ingestion",
            "proposals",
            "document.fact.v1",
            {
                **{
                    key: key
                    for key in [
                        "id",
                        "entity_kind",
                        "proposed_data",
                        "evidence",
                        "state",
                        "source_fingerprint",
                        "proposal_key",
                        "provenance_available",
                    ]
                },
                "source_id": "document_source_id",
            },
            [],
        ),
    ]
    targets = []
    datasets = {}
    for name, schema, table, record_type, mapping, vectors in definitions:
        datasets[name] = {
            "schema": schema,
            "table": table,
            "columns": list(mapping),
            "record_types": [record_type],
            "record_schemas": {record_type: schemas[record_type]},
            "vector_columns": vectors,
        }
        targets.append(
            {
                "id": name,
                "connection_ref": "ref:generic_sink",
                "dataset_ref": name,
                "mode": "upsert",
                "mapping": mapping,
                "record_types": [record_type],
            }
        )
    connections = [
        {
            "ref": "ref:paperless_generic",
            "driver": "paperless",
            "active": True,
            "secret_ref": "env:PIF_GENERIC_PAPERLESS_TOKEN",
            "config": {
                "url": "http://127.0.0.1:18080",
                "scope": "technical",
                "classification": "technical",
                "api_version": 10,
                "required_tags": [
                    tag_map[name] for name in [*domain.route.require_all_tags, domain.route.approval_tag]
                ],
                "blocked_tags": [tag_map[name] for name in domain.route.deny_any_tags],
                "allowed_owners": domain.route.approved_owner_ids,
                "allowed_document_types": [document.raw["document_type"]],
            },
        },
        json.loads((ROOT / "local/e2e_real/pif-real-config/local_llm.json").read_text()),
        json.loads((ROOT / "local/e2e_real/pif-real-config/local_embedding.json").read_text()),
        {
            "ref": "ref:generic_sink",
            "driver": "postgres",
            "active": True,
            "secret_ref": "env:PIF_GENERIC_SINK_DSN",
            "config": {"mode": "write", "datasets": datasets},
        },
    ]
    if options.original_pages:
        connections[0]["config"].update(content_mode="original_pages", max_original_bytes=67108864)
    pif("project", "add", PROJECT)
    directory = ROOT / f"local/e2e_real/pif-{options.isolated_name or 'generic'}-config"
    directory.mkdir(mode=0o700, exist_ok=True)
    for value in connections:
        value.update(api_version="pif/connection/v1", kind="connection")
        path = directory / (value["ref"][4:] + ".json")
        save(path, value)
        pif("connections", "add", str(path), "--project", PROJECT)
    wheel = ROOT / f"processors/document_ai/dist/pdkp_document_processors-{PROCESSOR_VERSION}-py3-none-any.whl"
    for name in ["document-prepare", "document-ai", "document-embeddings"]:
        pif(
            "processor",
            "publish",
            str(wheel),
            "--manifest",
            str(ROOT / f"processors/document_ai/dist/{name}.json"),
            "--project",
            PROJECT,
        )
        pif("processor", "approve", f"knowledge.{name}@{PROCESSOR_VERSION}", "--project", PROJECT)
        pif("processor", "deploy", f"knowledge.{name}@{PROCESSOR_VERSION}", "--project", PROJECT)
    token = (
        state.get("pif_token")
        or pif(
            "identity",
            "issue",
            "--name",
            "generic-ai-runner",
            "--project",
            PROJECT,
            *[
                x
                for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"]
                for x in ["--scope", scope]
            ],
            *[x for value in connections for x in ["--connection", value["ref"]]],
        )["token"]
    )
    pipeline = {
        "api_version": "pif/pipeline/v2",
        "kind": "pipeline",
        "project_id": PROJECT,
        "pipeline_id": "generic-documents-ai",
        "revision": 1,
        "source": {"type": "paperless", "connection_ref": "ref:paperless_generic"},
        "policy": {
            "default": "deny",
            "classification_scopes": ["technical"],
            "source_selectors": {"all": True},
        },
        "processors": [
            {
                "use": f"knowledge.document-prepare@{PROCESSOR_VERSION}",
                "with": {
                    "source_refs": {str(document.id): prepared.processor_reference()},
                    "single_page_only": not options.original_pages,
                },
            },
            {
                "use": f"knowledge.document-ai@{PROCESSOR_VERSION}",
                "with": {"provider_ref": "ref:local_llm", "field": "content"},
            },
            {
                "use": f"knowledge.document-embeddings@{PROCESSOR_VERSION}",
                "with": {"provider_ref": "ref:local_embedding", "field": "content"},
            },
        ],
        "targets": targets,
        "reprocessing": "snapshot",
    }
    state.update(
        domain=domain.model_dump(),
        registry=registry.model_dump(),
        prepared=dataclasses.asdict(prepared),
        pipeline=pipeline,
        pif_token=token,
        model_revision=MODEL_DIGEST,
        processor_release=f"knowledge.document-ai@{PROCESSOR_VERSION}",
    )
    save(STATE, state)
    print(
        json.dumps(
            {
                "generic_domain_prepared": True,
                "database": domain.database,
                "synthetic_astronomy_source": True,
                "targets": 3,
                "processors": 3,
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/generic_prepare_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "generic_prepare_error.private.json",
                }
            )
        )
        raise SystemExit(1)
