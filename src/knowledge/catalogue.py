"""Publish the reviewed domain policy in the Knowledge catalogue."""

import os

from pdkp_ai.model_policy import EMBEDDING_KEY
from psycopg.types.json import Jsonb

from .config import Domain, Registry
from .db import connection
from .embeddings import model_key

AIRFLOW_ADAPTERS = {"home": "home", "personal": "generic"}


def validate_airflow_registry(registry: Registry):
    if not registry.domains or any(
        domain.database == registry.control_database or (
            domain.enabled and (
                AIRFLOW_ADAPTERS.get(domain.id) != domain.adapter
                or (domain.id == "home" and domain.sensitivity != "technical")
                or model_key(domain.embedding) != EMBEDDING_KEY
            )
        )
        for domain in registry.domains
    ):
        raise ValueError("The catalogue policy does not match the reviewed Airflow domains and embedding model")


def register_airflow_domains(registry: Registry, dsn: str):
    validate_airflow_registry(registry)
    register_domains(registry, dsn=dsn, airflow=True)
    return {"domains": sorted(domain.id for domain in registry.domains)}


def register_domains(registry: Registry, *, dsn: str | None = None, airflow=False):
    with connection(dsn if dsn is not None else os.environ[registry.control_dsn_env]) as conn:
        if conn.execute("SELECT current_database() AS name").fetchone()["name"] != registry.control_database:
            raise ValueError("Connected to a different Knowledge catalogue database")
        if airflow:
            conn.execute("SET LOCAL row_security=off")
            has_receipts = conn.execute("""
                SELECT to_regprocedure('public.confirm_paperless_webhook_hints()') IS NOT NULL AS ready
            """).fetchone()["ready"]
            if not has_receipts:
                raise ValueError("Install the Airflow catalogue receipt migration before publishing the registry")
            locked = conn.execute("SELECT pg_try_advisory_xact_lock(718206) AS acquired").fetchone()["acquired"]
            if not locked:
                raise ValueError("Wait for the active Knowledge publication to finish")
        conn.execute("LOCK TABLE public.domains IN SHARE ROW EXCLUSIVE MODE")
        existing = {row["id"]: row for row in conn.execute("""
            SELECT id,database_name,adapter,route_revision,configuration,enabled FROM public.domains
        """).fetchall()}
        configured = {domain.id for domain in registry.domains}
        if airflow and any(record["enabled"] and name not in configured for name, record in existing.items()):
            raise ValueError("The reviewed registry must explicitly account for every enabled catalogue domain")
        for domain in registry.domains:
            previous = existing.get(domain.id)
            changed = previous is None or policy_changed(previous, domain, airflow=airflow)
            if changed:
                conn.execute("""
                    INSERT INTO public.domains(id,database_name,adapter,route_revision,configuration,enabled)
                    VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET
                        adapter=excluded.adapter,route_revision=excluded.route_revision,
                        configuration=excluded.configuration,enabled=excluded.enabled,updated_at=now()
                """, (domain.id, domain.database, domain.adapter, domain.route_revision,
                      Jsonb(domain.model_dump()), domain.enabled))
        # A domain removed from the legacy registry remains in its audit history.
        if not airflow:
            conn.execute("UPDATE public.domains SET enabled=false WHERE enabled AND NOT (id=ANY(%s))",
                         (sorted(configured),))


def policy_changed(previous, domain, *, airflow):
    if previous["database_name"] != domain.database:
        raise ValueError("Changing a domain database requires an explicit migration")
    # Newly added compatible defaults do not constitute a policy change.
    differs = Domain.model_validate(previous["configuration"]).model_dump() != domain.model_dump()
    reenabled = domain.enabled and not previous["enabled"]
    if (differs or (airflow and reenabled)) and previous["route_revision"] >= domain.route_revision:
        raise ValueError("Changed domain configuration requires an increased route_revision")
    return differs or previous["enabled"] != domain.enabled or previous["adapter"] != domain.adapter
