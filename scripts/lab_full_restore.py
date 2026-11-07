"""Full cold backup and isolated restore drill, using disposable services only."""

import hashlib
import json
import os
import shutil
import subprocess
from uuid import uuid4

import httpx
import psycopg
import yaml
from psycopg import sql

from knowledge.auth import authenticate
from knowledge.backup import restore_new_databases, snapshot, unpack
from knowledge.config import Registry
from knowledge.query import QueryService
from scripts.lab_env import ROOT, configure

RESTORE_ADMIN = "postgresql://postgres:lab-restore-only@127.0.0.1:55440/postgres"


def restored_dsn(database):
    params = psycopg.conninfo.conninfo_to_dict(RESTORE_ADMIN)
    params["dbname"] = database
    return psycopg.conninfo.make_conninfo(**params)


def command(args, env=None):
    return subprocess.run(
        args, check=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600
    )


def run():
    raise RuntimeError(
        "Legacy second-server restore retired: use the existing-cluster, fresh-database "
        "procedure in docs/BACKUP_RESTORE.md and scripts/e2e_private_restore.py. "
        "This entry point cannot start PostgreSQL or remove volumes."
    )


def _historical_second_server_restore():
    """Historical implementation retained for review; never called by the CLI."""
    configure()
    token_env = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(token_env)
    ids = json.loads((ROOT / "local/paperless-fixtures.json").read_text())["documents"]
    root = ROOT / "local" / ("restore-drill-" + uuid4().hex[:10])
    root.mkdir(mode=0o700)
    source = root / "source"
    source.mkdir()
    key = root / "key"
    key.write_text(os.urandom(32).hex())
    key.chmod(0o600)
    lab = ["docker", "compose", "-f", str(ROOT / "deploy/compose.lab.yaml")]
    restore = ["docker", "compose", "-f", str(ROOT / "deploy/compose.restore.yaml")]
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=30,
        headers={
            "Authorization": "Token " + token_env["PAPERLESS_READER_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        before = client.get(f"/api/documents/{ids['home']}/download/")
        before.raise_for_status()
        original_digest = hashlib.sha256(before.content).hexdigest()
        expected_count = client.get("/api/documents/").json()["count"]
    command(lab + ["stop", "paperless"])
    try:
        for name in ["media", "data", "consume", "export"]:
            target = source / ("paperless_" + name)
            target.mkdir()
            command(["docker", "cp", f"pdkp-lab-paperless-1:/usr/src/paperless/{name}/.", str(target)])
        configuration = source / "configuration"
        configuration.mkdir()
        for name in ["domains.lab.yaml", "identities.lab.json", "paperless.lab.json"]:
            shutil.copy2(ROOT / "local" / name, configuration / name)
        for name in ["compose.lab.yaml", "compose.yaml", "Containerfile.paperless-pt"]:
            shutil.copy2(ROOT / "deploy" / name, configuration / name)
        for name in ["pyproject.toml", "uv.lock"]:
            shutil.copy2(ROOT / name, configuration / name)
        databases = {
            name: dsn
            for name, dsn in [
                ("paperless", "postgresql://paperless_app:lab-paperless-only@127.0.0.1:55439/paperless"),
                ("knowledge_control", os.environ["CONTROL_MIGRATION_URL"]),
                ("home_knowledge", os.environ["HOME_MIGRATION_URL"]),
                ("sample_knowledge", os.environ["SAMPLE_MIGRATION_URL"]),
            ]
        }
        archive = snapshot(
            root / "backups", key, databases, {p.name: p for p in source.iterdir()}, quiesced=True
        )
    finally:
        command(lab + ["start", "paperless"])
    verified = unpack(archive, key, root / "verified")
    env = dict(os.environ, RESTORE_FILES=str(verified))
    command(restore + ["up", "-d", "--wait", "postgres", "broker"], env)
    names = restore_new_databases(verified, RESTORE_ADMIN)
    with psycopg.connect(RESTORE_ADMIN, autocommit=True) as conn:
        conn.execute("CREATE ROLE restore_paperless_app LOGIN PASSWORD 'lab-restore-app-only'")
        conn.execute("ALTER DATABASE restore_paperless OWNER TO restore_paperless_app")
        conn.execute("GRANT CONNECT ON DATABASE restore_paperless TO restore_paperless_app")
        for name in ["knowledge_control", "home_knowledge", "sample_knowledge"]:
            role = "reader_" + name
            conn.execute(
                sql.SQL("CREATE ROLE {} LOGIN PASSWORD {}").format(
                    sql.Identifier(role), sql.Literal("lab-" + role)
                )
            )
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier("restore_" + name), sql.Identifier(role)
                )
            )
    with psycopg.connect(restored_dsn("restore_paperless")) as conn:
        for (table,) in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'").fetchall():
            conn.execute(
                sql.SQL("ALTER TABLE public.{} OWNER TO restore_paperless_app").format(sql.Identifier(table))
            )
        for (sequence,) in conn.execute(
            "SELECT sequencename FROM pg_sequences WHERE schemaname='public'"
        ).fetchall():
            conn.execute(
                sql.SQL("ALTER SEQUENCE public.{} OWNER TO restore_paperless_app").format(
                    sql.Identifier(sequence)
                )
            )
        conn.execute("ALTER SCHEMA public OWNER TO restore_paperless_app")
    for name in ["knowledge_control", "home_knowledge", "sample_knowledge"]:
        role = "reader_" + name
        with psycopg.connect(restored_dsn("restore_" + name)) as conn:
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
    command(restore + ["up", "-d", "--wait", "--wait-timeout", "300", "paperless"], env)
    with httpx.Client(
        base_url="http://127.0.0.1:18090",
        trust_env=False,
        timeout=30,
        headers={
            "Authorization": "Token " + token_env["PAPERLESS_READER_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        assert client.get("/api/documents/").json()["count"] == expected_count
        original = client.get(f"/api/documents/{ids['home']}/download/")
        original.raise_for_status()
        assert hashlib.sha256(original.content).hexdigest() == original_digest
        content = client.get(f"/api/documents/{ids['scan']}/").json()["content"]
        assert "FORNO-PT-80" in content
    # Verify restored knowledge with per-database SELECT-only accounts and live restored Paperless ACL.
    config = yaml.safe_load((verified / "configuration/domains.lab.yaml").read_text())
    for d in config["domains"]:
        d["database"] = "restore_" + d["database"]
        os.environ[d["dsn_env"]] = (
            f"postgresql://reader_{d['database'][8:]}:lab-reader_{d['database'][8:]}@127.0.0.1:55440/{d['database']}"
        )
    os.environ["CONTROL_DATABASE_URL"] = (
        "postgresql://reader_knowledge_control:lab-reader_knowledge_control@127.0.0.1:55440/restore_knowledge_control"
    )
    os.environ["PAPERLESS_API_BASE"] = "http://127.0.0.1:18090"
    reg = Registry.model_validate(config)
    principal = authenticate(json.loads((ROOT / "local/credentials.lab.json").read_text())["home-reader"])
    rows = QueryService(reg, principal).search("home", "quartzo", "hybrid")
    assert rows[0]["paperless_document_id"] == ids["home"]
    result = {
        "isolated_databases": names,
        "paperless_document_count": expected_count,
        "original_sha256_matches": True,
        "portuguese_ocr_restored": True,
        "hybrid_search_restored": True,
        "archive": str(archive),
        "verified_directory": str(verified),
        "offsite_copy": "not_configured",
    }
    (ROOT / "local/full-restore-result.json").write_text(json.dumps(result, indent=2))
    command(restore + ["down", "--volumes"], env)
    print(json.dumps(result))


if __name__ == "__main__":
    run()
