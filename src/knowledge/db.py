from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]


@contextmanager
def connection(dsn: str):
    with psycopg.connect(
        dsn,
        connect_timeout=5,
        row_factory=dict_row,
        options="-c statement_timeout=15000 -c lock_timeout=5000",
    ) as conn:
        yield conn


def migrate(dsn: str, expected_database: str, paths: list[Path], *, namespace: str | None = None):
    with connection(dsn) as conn:
        actual = conn.execute("SELECT current_database() AS db").fetchone()["db"]
        if actual != expected_database or actual in {"postgres", "template0", "template1", "paperless"}:
            raise ValueError("Migration target is not the explicitly configured knowledge database")
        conn.execute("SELECT pg_advisory_xact_lock(718205)")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS public.knowledge_migrations "
            "(name text PRIMARY KEY, checksum text NOT NULL, applied_at timestamptz DEFAULT now())"
        )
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
