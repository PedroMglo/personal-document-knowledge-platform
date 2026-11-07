"""Print a reviewable SQL plan only. Never connects to PostgreSQL or executes DDL."""

import argparse
import hashlib

from psycopg import sql

from knowledge.config import Registry

parser = argparse.ArgumentParser()
parser.add_argument("--config", default="config/domains.example.yaml")
parser.add_argument("--stage", choices=["create", "grants", "pif-grants"], default="create")
args = parser.parse_args()
registry = Registry.load(args.config)


def role_prefix(domain_id):
    value = "pdkp_" + domain_id
    # PostgreSQL truncates identifiers at 63 bytes; the longest suffix is 11.
    # Keep different long domain IDs distinct instead of relying on truncation.
    return value if len(value) <= 52 else value[:43] + "_" + hashlib.sha256(value.encode()).hexdigest()[:8]


targets = [(registry.control_database, "pdkp_control", False)] + [
    (d.database, role_prefix(d.id), True) for d in registry.domains if d.enabled
]


def ident(value):
    return sql.Identifier(value).as_string()


print("-- REVIEW ONLY. Requires database owner approval, backup and rollback plan.")
print("\\set ON_ERROR_STOP on")
if args.stage == "create":
    print("CREATE ROLE paperless_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;")
    print("\\password paperless_app")
    print("CREATE DATABASE paperless OWNER paperless_app;")
    print("REVOKE ALL ON DATABASE paperless FROM PUBLIC;")
    print("GRANT CONNECT ON DATABASE paperless TO paperless_app;")
    print("\\connect paperless")
    print("REVOKE CREATE ON SCHEMA public FROM PUBLIC;")
for database, prefix, vector in targets:
    owner = prefix + "_migrator"
    runtime = prefix + "_runtime"
    writer = prefix + "_pif_writer"
    if args.stage == "create":
        for role in [owner, runtime] + ([writer] if vector else []):
            print(
                f"CREATE ROLE {ident(role)} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;"
            )
            print("\\password " + role)
        print(f"CREATE DATABASE {ident(database)} OWNER {ident(owner)};")
        print(f"REVOKE ALL ON DATABASE {ident(database)} FROM PUBLIC;")
        print(f"GRANT CONNECT ON DATABASE {ident(database)} TO {ident(owner)},{ident(runtime)};")
        if vector:
            print(f"GRANT CONNECT ON DATABASE {ident(database)} TO {ident(writer)};")
        print("\\connect " + database)
        print("REVOKE CREATE ON SCHEMA public FROM PUBLIC;")
        if vector:
            print("CREATE EXTENSION vector;\nCREATE EXTENSION pgcrypto;")
        print("-- Apply project migrations with this database migrator before stage grants.")
    elif args.stage == "grants":
        print("\\connect " + database)
        schemas = ["public"] if not vector else ["core", "documents", "search", "ingestion", "audit"]
        # Generic adapters may omit core: only grant on schemas actually present.
        for schema in schemas:
            if schema == "core" and any(
                d.database == database and d.adapter == "generic" for d in registry.domains
            ):
                continue
            print(f"GRANT USAGE ON SCHEMA {ident(schema)} TO {ident(runtime)};")
            print(
                f"GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {ident(schema)} TO {ident(runtime)};"
            )
            print(f"GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {ident(schema)} TO {ident(runtime)};")
        audit = "audit.events" if vector else "public.audit_events"
        print(f"REVOKE UPDATE,DELETE ON {audit} FROM {ident(runtime)};")
        print(f"REVOKE ALL ON public.knowledge_migrations FROM {ident(runtime)};")
        if vector:
            print(f"GRANT USAGE ON SCHEMA public TO {ident(runtime)};")
            print(f"GRANT SELECT ON public.pif_receipts TO {ident(runtime)};")
    elif vector:
        domain = next(d for d in registry.domains if d.database == database)
        if domain.adapter not in {"home", "generic"}:
            raise ValueError("External adapters must supply their reviewed PIF target grant plan")
        print("\\connect " + database)
        for schema in ["public", "documents", "search", "ingestion"] + (
            ["core"] if domain.adapter == "home" else []
        ):
            print(f"REVOKE CREATE ON SCHEMA {ident(schema)} FROM PUBLIC;")
            print(f"GRANT USAGE ON SCHEMA {ident(schema)} TO {ident(writer)};")
        tables = ["documents.chunks", "search.chunk_embeddings"]
        if domain.adapter == "home":
            tables += [
                "core." + name
                for name in [
                    "documented_rooms",
                    "documented_materials",
                    "documented_equipment",
                    "documented_energy",
                    "documented_maintenance",
                    "documented_relations",
                ]
            ]
            tables.append("ingestion.ai_pending_entities")
        else:
            tables.append("ingestion.proposals")
        for table in tables:
            print(f"GRANT SELECT,INSERT,DELETE ON {table} TO {ident(writer)};")
        print(f"GRANT SELECT ON search.embedding_models TO {ident(writer)};")
        print(f"GRANT SELECT,INSERT,UPDATE ON public.pif_receipts TO {ident(writer)};")
        print(
            "-- Writer receives no source activation, human reviews, inventory, DDL or migration privileges."
        )
print("-- Paperless runs its own migrations through its dedicated application owner, after approval.")
print("-- Never give any of these migration credentials to agents or running API services.")
