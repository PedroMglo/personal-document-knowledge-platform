"""Synthetic documents and index receipts for the hosted CI smoke test."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from pdkp_ai.model_policy import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS
from pdkp_paperless import source_document, with_file_revision
from psycopg import sql
from psycopg.conninfo import make_conninfo

from knowledge.catalogue import register_airflow_domains
from knowledge.config import Registry
from knowledge.db import bootstrap_airflow, connection
from knowledge.embeddings import model_key

PAPERLESS_TOKEN = "ci-paperless-reader-synthetic-only"
TAGS = {1: "Casa", 2: "Indexacao/Aprovada"}
DETAILS = {
    identifier: {
        "id": identifier, "title": label, "content": label, "owner": 7, "tags": [1, 2],
        "versions": [{"id": identifier, "checksum": f"{identifier:064x}"}],
    }
    for identifier, label in ((1, "Boreal native CI source"), (2, "Boreal previous CI source"))
}
BATCH = UUID(int=101)


def metadata(identifier):
    return {"has_archive_version": True, "original_checksum": DETAILS[identifier]["versions"][0]["checksum"]}


def seed(dsn, control_database):
    home_database = control_database + "_home"
    embedding = {"provider": "ollama", "model": EMBEDDING_MODEL,
                 "dimension": EMBEDDING_DIMENSIONS, "revision": MODELS[EMBEDDING_MODEL]}
    config = {"control_database": control_database, "domains": [
        {"id": "home", "database": home_database, "dsn_env": "CI_HOME_DATABASE_URL",
         "migration_dsn_env": "CI_HOME_MIGRATION_URL", "adapter": "home",
         "route": {"require_all_tags": ["Casa"], "approved_owner_ids": [7]},
         "processing_profile": "paperless-archive-pages-ai-v1",
         "embedding": embedding},
        {"id": "personal", "database": control_database + "_personal", "dsn_env": "CI_PERSONAL_DATABASE_URL",
         "migration_dsn_env": "CI_PERSONAL_MIGRATION_URL", "adapter": "generic",
         "sensitivity": "restricted", "allow_restricted": True,
         "route": {"require_all_tags": ["Sensivel/Restrito"], "deny_any_tags": ["Rever/Indexacao"],
                   "approval_tag": "Pessoal/Aprovado", "approved_owner_ids": [7]},
         "embedding": embedding},
    ]}
    registry = Registry.model_validate(config)
    domain_dsns = {domain.dsn_env: make_conninfo(dsn, dbname=domain.database) for domain in registry.domains}
    with psycopg.connect(dsn, autocommit=True) as conn:
        for domain in registry.domains:
            conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(domain.database)))
    bootstrap_airflow(dsn, control_database, "control")
    for domain in registry.domains:
        bootstrap_airflow(domain_dsns[domain.dsn_env], domain.database, domain.id)
    register_airflow_domains(registry, dsn)

    home = registry.domain("home")
    model = model_key(home.embedding)
    with connection(dsn) as control, connection(domain_dsns[home.dsn_env]) as domain:
        control.execute("""
            UPDATE public.domains SET last_paperless_scan_at=now(),last_paperless_scan_load_id='ci-load',
                last_paperless_scan_route_revision=route_revision
        """)
        domain.execute("INSERT INTO search.embedding_models(key,provider,dimension) VALUES (%s,'ollama',1024)", (model,))
        for identifier, raw in DETAILS.items():
            doc = source_document(with_file_revision(raw, metadata(identifier)), TAGS)
            source_id = UUID(int=identifier)
            domain.execute("""
                INSERT INTO documents.sources(id,paperless_id,paperless_version_id,title,content_fingerprint,
                    metadata_revision,model_key,route_revision,state,sensitivity)
                VALUES (%s,%s,%s,%s,%s,%s,%s,1,'active','technical')
            """, (source_id, identifier, doc.version_id, doc.title, doc.fingerprint, doc.metadata_revision, model))
            control.execute("""
                INSERT INTO public.document_routes(domain_id,paperless_id,state,fingerprint,metadata_revision,index_batch_id)
                VALUES ('home',%s,'active',%s,%s,%s)
            """, (identifier, doc.fingerprint, doc.metadata_revision, BATCH if identifier == 1 else None))
            if identifier != 1:
                continue
            domain.execute("""
                INSERT INTO ingestion.index_publications(batch_id,delivery_key,candidate_load_id,scan_id,source_id,
                    paperless_version_id,content_fingerprint,metadata_revision,route_revision,model_key,
                    processing_profile,chunk_count,record_count)
                VALUES (%s,repeat('b',64),'ci-index',%s,%s,%s,%s,%s,1,%s,%s,1,0)
            """, (BATCH, UUID(int=100), source_id, doc.version_id, doc.fingerprint, doc.metadata_revision, model,
                  home.processing_profile))
            domain.execute("""
                INSERT INTO ingestion.index_chunks(batch_id,chunk_id,chunk_no,physical_page,content,content_sha256,
                    page_revision,embedding)
                VALUES (%s,%s,0,1,%s,repeat('c',64),repeat('d',64),array_fill(1::real,ARRAY[1024])::public.vector)
            """, (BATCH, UUID(int=102), doc.content))
            domain.execute("UPDATE documents.sources SET index_batch_id=%s WHERE id=%s", (BATCH, source_id))
    return config, domain_dsns


@contextmanager
def paperless_fixture():
    visible = set(DETAILS)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            parts = urlsplit(self.path).path.strip("/").split("/")
            if self.headers.get("Authorization") != f"Token {PAPERLESS_TOKEN}":
                self.send_error(403)
                return
            if parts == ["api", "tags"]:
                value = {"results": [{"id": key, "name": name} for key, name in TAGS.items()], "next": None}
            elif (parts[:2] == ["api", "documents"] and len(parts) in (3, 4) and parts[2] in {"1", "2"}
                  and int(parts[2]) in visible):
                identifier = int(parts[2])
                value = metadata(identifier) if parts[-1] == "metadata" else DETAILS[identifier]
            else:
                self.send_error(404)
                return
            data = json.dumps(value).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-Api-Version", "10")
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", visible
        finally:
            server.shutdown()
            worker.join()
