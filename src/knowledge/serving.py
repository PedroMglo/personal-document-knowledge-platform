"""Start the Knowledge HTTP services without starting an indexer."""

import argparse
import os

from .config import Registry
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


def main():
    load_runtime_secrets()
    if os.environ.setdefault("KNOWLEDGE_INDEX_ORCHESTRATOR", "airflow") != "airflow":
        raise ValueError("The HTTP runtime requires Airflow index publications")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config")
    services = parser.add_subparsers(dest="service", required=True)
    for name, port in (("serve", 18081), ("mcp-http", 18082)):
        services.add_parser(name).add_argument("--port", type=int, default=port)
    args = parser.parse_args()
    run_http(Registry.load(args.config), args.service, args.port)


if __name__ == "__main__":
    main()
