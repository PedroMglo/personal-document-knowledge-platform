"""Rotate only the existing 55439 project's credentials, without altering documents.

Recovery: local/lab.database.private.pending.json is saved before the atomic SQL
transaction. If interrupted after COMMIT but before rename, test its admin DSN
and rename it to lab.database.private.json. All secrets remain 0600.
"""

import json
import os
import secrets

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

from scripts.lab_credentials import PATH, ROOT, load
from scripts.lab_databases import LAB_ADMIN


def main():
    os.umask(0o077)
    if load():
        print(json.dumps({"status": "already_hardened"}))
        return
    config = conninfo_to_dict(LAB_ADMIN)
    if config["host"] != "127.0.0.1" or config["port"] != "55439":
        raise RuntimeError("Refusing nonproject database endpoint")
    databases = {
        "postgres": "knowledge_control",
        "paperless_app": "paperless",
        "control_owner": "knowledge_control",
        "control_runtime": "knowledge_control",
        "home_owner": "home_knowledge",
        "home_runtime": "home_knowledge",
        "sample_owner": "sample_knowledge",
        "sample_runtime": "sample_knowledge",
    }
    passwords = {role: secrets.token_urlsafe(42) for role in databases}

    def dsn(role):
        return f"postgresql://{role}:{passwords[role]}@127.0.0.1:55439/{databases[role]}"

    environment = {
        name: dsn(role)
        for name, role in {
            "CONTROL_DATABASE_URL": "control_runtime",
            "CONTROL_MIGRATION_URL": "control_owner",
            "HOME_DATABASE_URL": "home_runtime",
            "HOME_MIGRATION_URL": "home_owner",
            "SAMPLE_DATABASE_URL": "sample_runtime",
            "SAMPLE_MIGRATION_URL": "sample_owner",
        }.items()
    }
    private = {
        "version": 1,
        "cluster": "127.0.0.1:55439",
        "admin_dsn": dsn("postgres"),
        "paperless_dsn": dsn("paperless_app"),
        "role_passwords": passwords,
        "environment": environment,
    }
    pending = PATH.with_name("lab.database.private.pending.json")
    pending.write_text(json.dumps(private, indent=2))
    pending.chmod(0o600)
    recovery = ROOT / "local/e2e_real/pre_hardening_credentials.private.json"
    recovery.write_text(json.dumps({"previous_admin_dsn": LAB_ADMIN, "scope": "project lab only"}))
    recovery.chmod(0o600)
    env_path = ROOT / "local/lab.private.env"
    env_path.write_text(
        "PDKP_LAB_POSTGRES_PASSWORD="
        + passwords["postgres"]
        + "\n"
        + "PDKP_LAB_PAPERLESS_PASSWORD="
        + passwords["paperless_app"]
        + "\n"
        + "PDKP_LAB_SECRET_KEY="
        + secrets.token_urlsafe(64)
        + "\n"
        + "PDKP_LAB_ADMIN_BOOTSTRAP_PASSWORD=\n"
    )
    env_path.chmod(0o600)
    with psycopg.connect(LAB_ADMIN) as conn:
        assert conn.execute("SELECT current_database()").fetchone()[0] == "knowledge_control"
        for role, password in passwords.items():
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(sql.Identifier(role), sql.Literal(password))
            )
    os.replace(pending, PATH)
    for role in databases:
        with psycopg.connect(dsn(role), connect_timeout=5) as conn:
            assert conn.execute("SELECT current_database()").fetchone()[0] == databases[role]
    print(
        json.dumps(
            {
                "status": "hardened",
                "database_roles_rotated": len(passwords),
                "paperless_login_password_changed": False,
                "personal_postgresql_touched": False,
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "recovery": "local/lab.database.private.pending.json",
                }
            )
        )
        raise SystemExit(1)
