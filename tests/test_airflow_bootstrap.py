import os

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from knowledge.db import ROOT, bootstrap_airflow, migrate

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("PDKP_CUTOVER_FIXTURE") != "yes", reason="Disposable PostgreSQL required"),
]

OLD_RELATIONS = (
    "public.pif_dispatches", "public.outbox", "public.sync_runs", "public.pif_receipts",
    "ingestion.ai_runs", "ingestion.proposals", "ingestion.jobs", "documents.chunks",
    "search.chunk_embeddings", "documents.readable_chunks", "search.readable_embeddings",
    "core.documented_entities",
)


@pytest.mark.parametrize("layout", ["control", "home", "personal"])
def test_bootstrap_initializes_only_the_requested_airflow_layout(layout):
    database = "pdkp_native_" + layout
    admin = os.environ["PDKP_CUTOVER_DSN"]
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))
    dsn = make_conninfo(admin, dbname=database)
    if layout == "personal":
        with psycopg.connect(dsn) as conn:
            conn.execute("CREATE EXTENSION vector WITH SCHEMA public")
    bootstrap_airflow(dsn, database, layout)
    bootstrap_airflow(dsn, database, layout)
    with pytest.raises(ValueError, match="different Knowledge layout"):
        wrong_layout = "personal" if layout == "home" else "home"
        bootstrap_airflow(dsn, database, wrong_layout)
    with pytest.raises(ValueError, match="different Knowledge layout"):
        migrate(dsn, database, [ROOT / "db/control/001_control.sql"])
    with psycopg.connect(dsn) as conn:
        assert conn.execute(
            "SELECT name FROM public.knowledge_migrations WHERE name LIKE 'airflow_layout/%'"
        ).fetchall() == [(f"airflow_layout/{layout}",)]
        assert conn.execute("SELECT count(to_regclass(name)) FROM unnest(%s::text[]) AS names(name)",
                            (list(OLD_RELATIONS),)).fetchone() == (0,)
        if layout == "control":
            assert conn.execute("""
                SELECT to_regclass('public.document_routes'),to_regprocedure('public.confirm_paperless_webhook_hints()')
            """).fetchone() == ("document_routes", "confirm_paperless_webhook_hints()")
        else:
            assert conn.execute("""
                SELECT to_regclass('documents.airflow_chunks'),to_regclass('search.airflow_embeddings'),
                       to_regclass('core.fact_source_provenance') IS NOT NULL
            """).fetchone() == ("documents.airflow_chunks", "search.airflow_embeddings", layout == "home")
            columns = conn.execute("""
                SELECT attname FROM pg_attribute WHERE attrelid='documents.sources'::regclass
                    AND attnum>0 AND NOT attisdropped
            """).fetchall()
            assert {"activation_run_id", "requested_pif_run_id", "requested_pif_created"}.isdisjoint(
                name for (name,) in columns
            )


def test_bootstrap_refuses_existing_data_and_migration_history():
    admin = os.environ["PDKP_CUTOVER_DSN"]
    database = "pdkp_native_occupied"
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(database)))
    dsn = make_conninfo(admin, dbname=database)
    with psycopg.connect(dsn) as conn:
        conn.execute("CREATE TABLE public.initial_data(id int); INSERT INTO public.initial_data VALUES (42)")
    with pytest.raises(ValueError, match="newly provisioned"):
        bootstrap_airflow(dsn, database, "control")
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT id FROM public.initial_data").fetchall() == [(42,)]
        assert conn.execute("SELECT to_regclass('public.knowledge_migrations')").fetchone() == (None,)
    migrate(dsn, database, [ROOT / "db/control/001_control.sql"])
    with pytest.raises(ValueError, match="different Knowledge layout"):
        bootstrap_airflow(dsn, database, "control")
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT name FROM public.knowledge_migrations").fetchall() == [
            ("db/control/001_control.sql",),
        ]
