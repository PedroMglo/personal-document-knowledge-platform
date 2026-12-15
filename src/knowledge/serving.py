"""Start the Knowledge HTTP services without starting an indexer."""

import argparse
import os
import sys

import psycopg

from .config import Registry
from .db import connection
from .runtime_secrets import load_runtime_secrets


def run_http(registry: Registry, service: str, port: int):
    import uvicorn

    for name in {"CONTROL_MIGRATION_URL", *(d.migration_dsn_env for d in registry.domains),
                 "PAPERLESS_ADMIN_TOKEN", "PAPERLESS_SETUP_TOKEN", registry.sync_token_env}:
        os.environ.pop(name, None)

    if service == "serve":
        from .api import create_app

        app = create_app(registry)
    else:
        for name in {registry.control_dsn_env, *(d.dsn_env for d in registry.domains)}:
            os.environ.pop(name, None)
        for name in list(os.environ):
            if name.startswith("PAPERLESS_") and name.endswith("_TOKEN"):
                os.environ.pop(name, None)
        from .mcp_server import http_app

        app = http_app()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)


def check_index_readiness(registry: Registry):
    enabled = [domain for domain in registry.domains if domain.enabled]
    with connection(os.environ[registry.control_dsn_env]) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        if conn.execute("SELECT current_database() AS name").fetchone()["name"] != registry.control_database:
            raise ValueError("The serving DSN does not address the reviewed Knowledge catalogue")
        active = {row["id"]: (row["database_name"], row["route_revision"]) for row in conn.execute(
            "SELECT id,database_name,route_revision FROM public.domains WHERE enabled"
        )}
        if active != {domain.id: (domain.database, domain.route_revision) for domain in enabled}:
            raise ValueError("The serving registry does not match the enabled Knowledge catalogue")
        conn.execute("SELECT domain_id,paperless_id,index_batch_id FROM public.document_routes LIMIT 0")
    for domain in enabled:
        with connection(domain.dsn()) as conn:
            conn.execute("SET TRANSACTION READ ONLY")
            conn.execute("SELECT paperless_id,metadata_revision,index_batch_id FROM documents.sources LIMIT 0")
            conn.execute("SELECT id,source_id FROM documents.airflow_chunks LIMIT 0")
            conn.execute("SELECT chunk_id,model_key FROM search.airflow_embeddings LIMIT 0")


def main():
    load_runtime_secrets()
    if os.environ.setdefault("KNOWLEDGE_INDEX_ORCHESTRATOR", "airflow") != "airflow":
        raise ValueError("The HTTP runtime requires Airflow index publications")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    services = parser.add_subparsers(dest="service", required=True)
    for name, port in (("serve", 18081), ("mcp-http", 18082)):
        services.add_parser(name).add_argument("--port", type=int, default=port)
    services.add_parser("check-index", help="Verify catalogue and Airflow index access using the serving identity")
    args = parser.parse_args()
    registry = Registry.load(args.config)
    if args.service == "check-index":
        try:
            check_index_readiness(registry)
        except (KeyError, ValueError, psycopg.Error) as error:
            print(f"Knowledge index readiness failed ({type(error).__name__})", file=sys.stderr)
            raise SystemExit(1) from None
        return
    run_http(registry, args.service, args.port)


if __name__ == "__main__":
    main()
