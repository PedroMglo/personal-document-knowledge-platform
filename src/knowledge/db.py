from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
AIRFLOW_LAYOUTS = {
    "control": ("db/native/control.sql", "db/control/005_index_publications.sql",
                "db/control/006_airflow_reconciliation_receipts.sql", "db/control/007_airflow_webhook_receipts.sql"),
    "home": ("db/native/documents.sql", "db/native/home.sql", "db/migrations/011_home_fact_provenance.sql",
             "db/native/index.sql", "db/index/002_documentary_review_history.sql", "db/index/003_airflow_query_views.sql"),
    "personal": ("db/native/documents.sql", "db/native/index.sql", "db/index/002_documentary_review_history.sql",
                 "db/index/003_airflow_query_views.sql"),
}


@contextmanager
def connection(dsn: str):
    with psycopg.connect(
        dsn,
        connect_timeout=5,
        row_factory=dict_row,
        options="-c statement_timeout=15000 -c lock_timeout=5000",
    ) as conn:
        yield conn


def bootstrap_airflow(dsn: str, expected_database: str, layout: str):
    paths = [ROOT / path for path in AIRFLOW_LAYOUTS[layout]]
    migrate(dsn, expected_database, paths, airflow_layout=layout, initialize_airflow=True)


def verify_layout(conn, layout, *, initialize):
    marker = f"airflow_layout/{layout}" if layout else None
    has_ledger = conn.execute("SELECT to_regclass('public.knowledge_migrations') IS NOT NULL AS present").fetchone()
    if has_ledger["present"]:
        locations = conn.execute("""
            SELECT name,checksum FROM public.knowledge_migrations WHERE name LIKE 'airflow_layout/%'
        """).fetchall()
        names = tuple(row["name"] for row in locations)
        allowed = {(marker,)} if marker else {()}
        if marker and not initialize:
            allowed.add((marker + "/retired",))
        if names not in allowed or any(
            hashlib.sha256(row["name"].encode()).hexdigest() != row["checksum"] for row in locations
        ):
            raise ValueError("This database already has a different Knowledge layout")
    elif marker and not initialize:
        raise ValueError("This database has no installed Airflow layout")
    elif marker and conn.execute("""
        SELECT EXISTS (
            SELECT FROM pg_catalog.pg_namespace WHERE nspname !~ '^pg_' AND nspname NOT IN ('public','information_schema')
            UNION ALL
            SELECT FROM pg_catalog.pg_class WHERE relnamespace='public'::regnamespace
                AND relkind IN ('r','p','v','m','S','f')
            UNION ALL
            SELECT FROM pg_catalog.pg_proc p WHERE p.pronamespace='public'::regnamespace AND NOT EXISTS (
                SELECT FROM pg_catalog.pg_depend d WHERE d.classid='pg_catalog.pg_proc'::regclass
                    AND d.objid=p.oid AND d.refclassid='pg_catalog.pg_extension'::regclass AND d.deptype='e')
        ) AS occupied
    """).fetchone()["occupied"]:
        raise ValueError("Airflow bootstrap requires a newly provisioned Knowledge database")
    return marker if not has_ledger["present"] else None


def migrate(dsn: str, expected_database: str, paths: list[Path], *, namespace: str | None = None,
            airflow_layout: str | None = None, initialize_airflow: bool = False):
    with connection(dsn) as conn:
        actual = conn.execute("SELECT current_database() AS db").fetchone()["db"]
        if actual != expected_database or actual in {"postgres", "template0", "template1", "paperless"}:
            raise ValueError("Migration target is not the explicitly configured knowledge database")
        conn.execute("SELECT pg_advisory_xact_lock(718205)")
        if airflow_layout:
            conn.execute("SET LOCAL search_path = pg_catalog, public")
        marker = verify_layout(conn, airflow_layout, initialize=initialize_airflow)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS public.knowledge_migrations "
            "(name text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
        if marker:
            digest = hashlib.sha256(marker.encode()).hexdigest()
            conn.execute("INSERT INTO public.knowledge_migrations(name, checksum) VALUES (%s,%s)", (marker, digest))
        for path in paths:
            body = path.read_text()
            digest = hashlib.sha256(body.encode()).hexdigest()
            try:
                name = str(path.relative_to(ROOT))
            except ValueError:
                import re

                if not namespace or not re.fullmatch(r"[a-z][a-z0-9_.-]{0,80}", namespace):
                    raise ValueError("External adapter migrations require a stable namespace") from None
                name = f"plugins/{namespace}/{path.name}"
            previous = conn.execute(
                "SELECT checksum FROM public.knowledge_migrations WHERE name=%s", (name,)
            ).fetchone()
            if previous:
                if previous["checksum"] != digest:
                    raise ValueError(f"Applied migration changed: {name}")
                continue
            body = "\n".join(
                line for line in body.splitlines() if line.strip().upper() not in {"BEGIN;", "COMMIT;"}
            )
            conn.execute(body, prepare=False)
            conn.execute(
                "INSERT INTO public.knowledge_migrations(name, checksum) VALUES (%s,%s)", (name, digest)
            )


def record_airflow_retirement(conn, layout):
    marker = f"airflow_layout/{layout}/retired"
    conn.execute("SELECT pg_advisory_xact_lock(718205)")
    conn.execute("""
        INSERT INTO public.knowledge_migrations(name,checksum) VALUES (%s,%s)
        ON CONFLICT(name) DO NOTHING
    """, (marker, hashlib.sha256(marker.encode()).hexdigest()))
    verify_layout(conn, layout, initialize=False)
