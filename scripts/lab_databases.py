#!/usr/bin/env python3
"""Explicit disposable-only bootstrap with separate migrator/runtime identities."""

import os

import psycopg
from psycopg import sql

from scripts.lab_credentials import load

LAB_ADMIN = "postgresql://postgres:lab-only-synthetic@127.0.0.1:55439/knowledge_control"
_private = load()
if _private:
    LAB_ADMIN = _private["admin_dsn"]
DATABASES = {
    "paperless": "paperless_app",
    "knowledge_control": "control_owner",
    "home_knowledge": "home_owner",
    "sample_knowledge": "sample_owner",
}


def provision():
    if os.environ.get("PDKP_DISPOSABLE") != "yes":
        raise SystemExit("Set PDKP_DISPOSABLE=yes; this tool only addresses loopback port 55439")
    with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
        for database, owner in DATABASES.items():
            password = (
                _private["role_passwords"][owner]
                if _private
                else "lab-paperless-only"
                if database == "paperless"
                else "lab-" + owner
            )
            if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (owner,)).fetchone():
                conn.execute(
                    sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(owner), sql.Literal(password)
                    )
                )
            if not conn.execute("SELECT 1 FROM pg_database WHERE datname=%s", (database,)).fetchone():
                conn.execute(
                    sql.SQL("CREATE DATABASE {} OWNER {}").format(
                        sql.Identifier(database), sql.Identifier(owner)
                    )
                )
            conn.execute(
                sql.SQL("ALTER DATABASE {} OWNER TO {}").format(
                    sql.Identifier(database), sql.Identifier(owner)
                )
            )
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(database)))
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(database), sql.Identifier(owner)
                )
            )
            if database != "paperless":
                runtime = owner.replace("owner", "runtime")
                if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (runtime,)).fetchone():
                    conn.execute(
                        sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                            sql.Identifier(runtime),
                            sql.Literal(
                                _private["role_passwords"][runtime] if _private else "lab-" + runtime
                            ),
                        )
                    )
                conn.execute(
                    sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                        sql.Identifier(database), sql.Identifier(runtime)
                    )
                )
    # Extension installation is a provisioning privilege, never runtime.
    for database in ("home_knowledge", "sample_knowledge"):
        with psycopg.connect(LAB_ADMIN.replace("knowledge_control", database)) as conn:
            conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
            conn.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")


def grants():
    for database, owner in DATABASES.items():
        if database == "paperless":
            continue
        runtime = owner.replace("owner", "runtime")
        with psycopg.connect(LAB_ADMIN.replace("knowledge_control", database)) as conn:
            schemas = [
                r[0]
                for r in conn.execute(
                    "SELECT nspname FROM pg_namespace WHERE "
                    "nspname NOT LIKE 'pg_%' AND nspname<>'information_schema'"
                )
            ]
            for schema in schemas:
                conn.execute(sql.SQL("REVOKE CREATE ON SCHEMA {} FROM PUBLIC").format(sql.Identifier(schema)))
                conn.execute(
                    sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(runtime)
                    )
                )
                conn.execute(
                    sql.SQL("GRANT SELECT,INSERT,UPDATE,DELETE ON ALL TABLES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(runtime)
                    )
                )
                conn.execute(
                    sql.SQL("GRANT USAGE,SELECT ON ALL SEQUENCES IN SCHEMA {} TO {}").format(
                        sql.Identifier(schema), sql.Identifier(runtime)
                    )
                )
            if database != "knowledge_control":
                conn.execute(
                    sql.SQL("REVOKE UPDATE,DELETE ON audit.events FROM {}").format(sql.Identifier(runtime))
                )
            else:
                conn.execute(
                    sql.SQL("REVOKE UPDATE,DELETE ON audit_events FROM {}").format(sql.Identifier(runtime))
                )
            conn.execute(
                sql.SQL("REVOKE ALL ON public.knowledge_migrations FROM {}").format(sql.Identifier(runtime))
            )


if __name__ == "__main__":
    provision()
