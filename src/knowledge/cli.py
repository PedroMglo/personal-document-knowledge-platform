from __future__ import annotations

import argparse
import json
import os

from .adapters import adapter
from .catalogue import register_airflow_domains, validate_airflow_registry
from .config import Registry
from .db import ROOT, bootstrap_airflow, connection


def migrate_registry(registry):
    validate_airflow_registry(registry)
    control_dsn = os.environ.get("CONTROL_MIGRATION_URL") or os.environ[registry.control_dsn_env]
    databases = [(domain.dsn(migrate=True), domain.database, domain.id)
                 for domain in registry.domains if domain.enabled]
    bootstrap_airflow(control_dsn, registry.control_database, "control")
    for dsn, database, layout in databases:
        bootstrap_airflow(dsn, database, layout)
    register_airflow_domains(registry, control_dsn)


def main():
    from .runtime_secrets import load_runtime_secrets

    load_runtime_secrets()
    parser = argparse.ArgumentParser(description="Private document knowledge operations")
    parser.add_argument("--config")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("validate")
    sub.add_parser("doctor")
    paperless_setup = sub.add_parser("configure-paperless")
    paperless_setup.add_argument("--owner-id", type=int, required=True)
    paperless_setup.add_argument("--apply", action="store_true")
    paperless_setup.add_argument("--archive-generation", choices=["auto", "always", "never"])
    mig = sub.add_parser("migrate", help="Initialize newly provisioned Airflow knowledge databases")
    mig.add_argument("--apply", action="store_true", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=18081)
    mcp = sub.add_parser("mcp-http")
    mcp.add_argument("--port", type=int, default=18082)
    room = sub.add_parser("room")
    room.add_argument("domain")
    room.add_argument("property_id")
    room.add_argument("slug")
    room.add_argument("name")
    prop = sub.add_parser("property")
    prop.add_argument("domain")
    prop.add_argument("name")
    args = parser.parse_args()
    registry = Registry.load(args.config)
    if args.command == "doctor":
        for name in {
            "CONTROL_MIGRATION_URL",
            *(d.migration_dsn_env for d in registry.domains),
            "PAPERLESS_ADMIN_TOKEN",
            "PAPERLESS_SETUP_TOKEN",
        }:
            os.environ.pop(name, None)
    if args.command == "validate":
        for domain in registry.domains:
            adapter(domain.adapter)
        print(json.dumps({"valid": True, "domains": [d.id for d in registry.domains if d.enabled]}))
    elif args.command == "doctor":
        from .diagnostics import diagnose

        print(json.dumps(diagnose(registry), default=str, indent=2))
    elif args.command == "configure-paperless":
        from .paperless import Paperless
        from .paperless_admin import taxonomy

        client = Paperless(os.environ[registry.paperless_api_env], os.environ["PAPERLESS_SETUP_TOKEN"])
        try:
            print(
                json.dumps(
                    taxonomy(
                        client,
                        args.owner_id,
                        [tag for d in registry.domains if d.enabled for tag in d.route.require_all_tags],
                        args.apply,
                        archive_generation=args.archive_generation,
                    )
                )
            )
        finally:
            client.close()
    elif args.command == "migrate":
        migrate_registry(registry)
        print("Migrations applied with checksums")
    elif args.command in {"serve", "mcp-http"}:
        from .serving import run_http

        run_http(registry, args.command, args.port)
    elif args.command in {"room", "property"}:
        domain = registry.domain(args.domain)
        if "rooms" not in adapter(domain.adapter).capabilities():
            raise ValueError("Domain does not support rooms")
        with connection(domain.dsn(migrate=True)) as conn:
            if args.command == "property":
                print(
                    conn.execute(
                        "INSERT INTO core.properties(name) VALUES(%s) RETURNING id", (args.name,)
                    ).fetchone()["id"]
                )
            else:
                # Operator-only DDL; API/agents never receive a migration credential.
                import importlib.util

                spec = importlib.util.spec_from_file_location("add_room", ROOT / "scripts/add_room.py")
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                module.register_room(conn, args.slug, args.name, args.property_id)


if __name__ == "__main__":
    main()
