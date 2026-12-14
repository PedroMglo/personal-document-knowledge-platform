from __future__ import annotations

import os

from psycopg.types.json import Jsonb

from .config import Domain, Registry
from .contracts import IndexJob, PIFAdapter
from .db import connection
from .embeddings import model_key
from .indexing import index_document, revoke
from .paperless import Paperless, eligible


def register_domains(registry: Registry):
    with connection(os.environ[registry.control_dsn_env]) as conn:
        # A removed/disabled domain remains auditable but cannot receive new work.
        conn.execute("UPDATE domains SET enabled=false")
        for d in registry.domains:
            old = conn.execute(
                "SELECT database_name,route_revision,configuration FROM domains WHERE id=%s", (d.id,)
            ).fetchone()
            if old:
                if old["database_name"] != d.database:
                    raise ValueError("Changing a domain database requires an explicit migration")
                # Newly added compatible defaults do not constitute a policy change.
                previous_configuration = Domain.model_validate(old["configuration"]).model_dump()
                if previous_configuration != d.model_dump() and old["route_revision"] >= d.route_revision:
                    raise ValueError("Changed domain configuration requires an increased route_revision")
            conn.execute(
                "INSERT INTO domains(id,database_name,adapter,route_revision,configuration,enabled) "
                "VALUES(%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO UPDATE SET "
                "adapter=excluded.adapter,route_revision=excluded.route_revision,"
                "configuration=excluded.configuration,enabled=excluded.enabled,updated_at=now()",
                (d.id, d.database, d.adapter, d.route_revision, Jsonb(d.model_dump()), d.enabled),
            )


def set_route(registry, domain, doc_id, state, fingerprint=None, metadata=None):
    with connection(os.environ[registry.control_dsn_env]) as conn:
        conn.execute(
            "INSERT INTO document_routes(domain_id,paperless_id,state,fingerprint,metadata_revision) "
            "VALUES(%s,%s,%s,%s,%s) ON CONFLICT(domain_id,paperless_id) DO UPDATE SET "
            "state=excluded.state,fingerprint=excluded.fingerprint,"
            "metadata_revision=excluded.metadata_revision,index_batch_id=NULL,checked_at=now()",
            (domain.id, doc_id, state, fingerprint, metadata),
        )
        if state == "revoked":
            conn.execute(
                "UPDATE outbox SET state='cancelled',updated_at=now() WHERE domain_id=%s "
                "AND paperless_id=%s AND state IN ('pending','failed','dispatched')",
                (domain.id, doc_id),
            )


def reconcile(registry: Registry, mode="local", pif: PIFAdapter | None = None) -> dict:
    """Full bounded backfill/reconciliation, intentionally not a generic ETL engine.

    A session advisory lock serializes reconcilers. Persistent pending outbox rows
    survive crashes; a complete rerun repairs them without relying on event delivery.
    """
    control_dsn = os.environ[registry.control_dsn_env]
    with connection(control_dsn) as lock:
        if not lock.execute("SELECT pg_try_advisory_lock(718206) AS acquired").fetchone()["acquired"]:
            return {"status": "already_running", "processed": 0}
        lock.commit()
        return _reconcile(registry, mode, pif)


def _reconcile(registry, mode, pif):
    control_dsn = os.environ[registry.control_dsn_env]
    with connection(control_dsn) as conn:
        run = conn.execute("INSERT INTO sync_runs DEFAULT VALUES RETURNING id").fetchone()["id"]
    if mode == "pif" and pif is None and os.environ.get("KNOWLEDGE_PIF_BINDINGS_FILE"):
        from .pif_sync import reconcile_pif

        try:
            result = reconcile_pif(registry)
            with connection(control_dsn) as conn:
                conn.execute(
                    "UPDATE sync_runs SET status='completed',finished_at=now(),processed=%s WHERE id=%s",
                    (result["processed"], run),
                )
            return {**result, "run_id": str(run)}
        except Exception as exc:
            with connection(control_dsn) as conn:
                conn.execute(
                    "UPDATE sync_runs SET status='failed',finished_at=now(),error_code=%s WHERE id=%s",
                    (type(exc).__name__, run),
                )
            raise
    paperless = Paperless(os.environ[registry.paperless_api_env], os.environ[registry.sync_token_env])
    processed = 0
    try:
        tags = paperless.tags()
        # Complete enumeration must succeed before treating missing objects as revoked.
        visible_ids = {x["id"] for x in paperless.objects("documents")}
        for domain in registry.domains:
            if not domain.enabled:
                continue
            with connection(domain.dsn()) as conn:
                known = {r["paperless_id"]: r for r in conn.execute("SELECT * FROM documents.sources")}
            for doc_id in sorted(visible_ids | set(known)):
                doc = paperless.get_document(doc_id, tags) if doc_id in visible_ids else None
                if doc is None or not eligible(doc, domain):
                    set_route(registry, domain, doc_id, "revoked")
                    revoke(domain, doc_id)
                    continue
                previous = known.get(doc_id)
                if (
                    previous
                    and previous["state"] == "active"
                    and (
                        previous["content_fingerprint"] == doc.fingerprint
                        and previous["metadata_revision"] == doc.metadata_revision
                        and previous["route_revision"] == domain.route_revision
                        and previous["model_key"] == model_key(domain.embedding)
                        and previous["indexed_profile"] == domain.processing_profile
                    )
                ):
                    set_route(registry, domain, doc_id, "active", doc.fingerprint, doc.metadata_revision)
                    continue
                set_route(registry, domain, doc_id, "pending", doc.fingerprint, doc.metadata_revision)
                job = IndexJob.create(doc, domain, str(run))
                with connection(control_dsn) as conn:
                    conn.execute(
                        "INSERT INTO outbox(idempotency_key,domain_id,paperless_id,payload) "
                        "VALUES(%s,%s,%s,%s) ON CONFLICT(idempotency_key) DO UPDATE SET "
                        "state='pending',updated_at=now()",
                        (job.idempotency_key, domain.id, doc_id, Jsonb(job.model_dump())),
                    )
                try:
                    if mode == "pif":
                        (pif or PIFAdapter()).dispatch(job)
                        status = "dispatched"
                    elif mode == "local":
                        index_document(domain, doc)
                        # Verify again after expensive embeddings; stale jobs cannot activate a changed source.
                        current = paperless.get_document(doc_id, tags=None)
                        if (
                            not current
                            or not eligible(current, domain)
                            or current.fingerprint != doc.fingerprint
                            or current.metadata_revision != doc.metadata_revision
                        ):
                            revoke(domain, doc_id)
                            set_route(registry, domain, doc_id, "revoked")
                            status = "superseded"
                        else:
                            set_route(
                                registry, domain, doc_id, "active", doc.fingerprint, doc.metadata_revision
                            )
                            status = "completed"
                    else:
                        raise ValueError("Unknown synchronization mode")
                    with connection(control_dsn) as conn:
                        conn.execute(
                            "UPDATE outbox SET state=%s,attempts=attempts+1,error_code=NULL,"
                            "updated_at=now() WHERE idempotency_key=%s",
                            (status, job.idempotency_key),
                        )
                        if status == "completed":
                            conn.execute(
                                "UPDATE outbox SET state='superseded',updated_at=now() "
                                "WHERE domain_id=%s AND paperless_id=%s AND idempotency_key<>%s "
                                "AND state IN ('pending','failed','dispatched')",
                                (domain.id, doc_id, job.idempotency_key),
                            )
                    processed += 1
                except Exception as exc:
                    with connection(control_dsn) as conn:
                        conn.execute(
                            "UPDATE outbox SET state='failed',attempts=attempts+1,error_code=%s,"
                            "updated_at=now() WHERE idempotency_key=%s",
                            (type(exc).__name__, job.idempotency_key),
                        )
                    raise
        with connection(control_dsn) as conn:
            conn.execute(
                "UPDATE sync_runs SET status='completed',finished_at=now(),processed=%s WHERE id=%s",
                (processed, run),
            )
            conn.execute("UPDATE webhook_hints SET processed_at=now() WHERE processed_at IS NULL")
        return {"status": "completed", "processed": processed, "run_id": str(run)}
    except Exception as exc:
        with connection(control_dsn) as conn:
            conn.execute(
                "UPDATE sync_runs SET status='failed',finished_at=now(),error_code=%s WHERE id=%s",
                (type(exc).__name__, run),
            )
        raise
    finally:
        paperless.close()
