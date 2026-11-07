"""Knowledge-owned activation gate after delivery by the actual PIF engine.

No connectors, processors, inference, retry engine or routing live here. The
authenticated source is checked before preparation and after PIF completion.
This module does not claim a PIF execution occurred merely because SQL exists.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from .adapters import adapter
from .auth import Denied
from .db import connection
from .embeddings import model_key
from .paperless import Paperless, eligible
from .sync import set_route


@dataclass(frozen=True)
class PreparedSource:
    source_id: str
    paperless_id: int
    fingerprint: str
    metadata_revision: str
    route_revision: int

    def processor_reference(self):
        return {
            "source_uuid": self.source_id,
            "content_fingerprint": self.fingerprint,
            "metadata_revision": self.metadata_revision,
        }


def prepare_source(registry, domain, document):
    if not eligible(document, domain):
        raise Denied("Explicit source routing approval required")
    set_route(registry, domain, document.id, "pending", document.fingerprint, document.metadata_revision)
    with connection(domain.dsn()) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (document.id,))
        key = model_key(domain.embedding)
        conn.execute(
            "INSERT INTO search.embedding_models(key,provider,dimension) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
            (key, domain.embedding.provider, domain.embedding.dimension),
        )
        actual = conn.execute(
            "SELECT provider,dimension FROM search.embedding_models WHERE key=%s", (key,)
        ).fetchone()
        if (
            actual["provider"] != domain.embedding.provider
            or actual["dimension"] != domain.embedding.dimension
        ):
            raise ValueError("Embedding registry contract mismatch")
        row = conn.execute(
            "INSERT INTO documents.sources(paperless_id,title,content_fingerprint,metadata_revision,route_revision,model_key,indexed_profile,state,sensitivity,last_synced_at) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,'pending',%s,now()) ON CONFLICT(paperless_id) DO UPDATE SET "
            "title=excluded.title,content_fingerprint=excluded.content_fingerprint,metadata_revision=excluded.metadata_revision,"
            "route_revision=excluded.route_revision,model_key=excluded.model_key,indexed_profile=excluded.indexed_profile,"
            "state='pending',activation_run_id=NULL,sensitivity=excluded.sensitivity,last_synced_at=now() RETURNING id",
            (
                document.id,
                document.title,
                document.fingerprint,
                document.metadata_revision,
                domain.route_revision,
                key,
                domain.processing_profile,
                domain.sensitivity,
            ),
        ).fetchone()
        # PIF alone replaces/retracts its source partitions. An authorized source
        # with temporarily empty OCR is deferred, not revoked: deleting its rows
        # here would destroy the previous snapshot before PIF can preserve it.
        # The pending state/route above hides both old and partial candidate data;
        # activation still requires succeeded, current receipts and live revision.
        conn.execute(
            "DELETE FROM documents.chunks WHERE source_id=%s AND pif_project IS NULL",
            (row["id"],),
        )
    return PreparedSource(
        str(row["id"]), document.id, document.fingerprint, document.metadata_revision, domain.route_revision
    )


def fetch_execution_audit(client, run_id, transport, supplied=None):
    if transport == "run-snapshot-v1":
        if supplied is None:
            if not callable(getattr(client, "audit", None)):
                raise Denied("Approved complete PIF audit SDK required")
            supplied = client.audit(run_id)
        if not isinstance(supplied, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("body"), dict)
            or row["body"].get("run_id") != run_id for row in supplied
        ):
            raise Denied("Scoped complete PIF run audit required")
        return supplied
    if transport == "project-window":
        return client.request("GET", "/v1/logs")
    raise Denied("Unsupported PIF audit transport")


def activate_delivery(
    registry,
    domain,
    prepared,
    *,
    client,
    run_id,
    project,
    pipeline,
    target_ids,
    processor_release,
    metrics,
    execution_profile="dataset",
    audit_transport="project-window",
    execution_audit=None,
):
    if execution_profile not in {"dataset", "source"}:
        raise Denied("Unsupported PIF execution profile")
    status = client.status(run_id)
    if (
        status["id"] != run_id
        or status["project"] != project
        or status["state"] != "succeeded"
        or status["pipeline"] != pipeline
    ):
        raise Denied("Successful scoped PIF execution required")
    if not re.fullmatch(r"[a-f0-9]{64}", str(metrics.get("model_revision", ""))):
        raise Denied("Pinned inference model proof required")
    audit = fetch_execution_audit(client, run_id, audit_transport, execution_audit)
    if not isinstance(audit, list):
        raise Denied("Authenticated PIF audit required")
    events = [row for row in audit if row.get("body", {}).get("run_id") == run_id]
    inference = next(
        (
            row["body"]
            for row in events
            if row.get("event") == "inference_completed" and row["body"].get("release") == processor_release
        ),
        None,
    )
    embedding = next((row["body"] for row in events if row.get("event") == "embedding_completed"), None)
    for proof in [inference, embedding]:
        values = proof.get("metrics", {}) if proof else {}
        if (
            not proof
            or values.get("calls", 0) < 1
            or values.get("gpu_verified") != 1
            or values.get("gpu_size_vram", 0) <= 0
            or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+-]*", proof.get("runtime_version", ""))
        ):
            raise Denied("Actual local GPU inference audit required")
    if inference["model_revision"].removeprefix("sha256:") != metrics["model_revision"]:
        raise Denied("Extraction model differs from approved audit")
    if (
        embedding["model_id"] != domain.embedding.model
        or embedding["model_revision"].removeprefix("sha256:") != domain.embedding.revision
    ):
        raise Denied("Embedding model differs from approved audit")
    deliveries = {}
    for row in events:
        expected_event = "source_target_confirmed" if execution_profile == "source" else "target_confirmed"
        if row.get("event") == expected_event:
            body = row["body"]
            if execution_profile == "source" and body.get("source_id") != str(prepared.paperless_id):
                continue
            if body.get("revoked"):
                deliveries.pop(body["target"], None)
            else:
                deliveries[body["target"]] = body["delivery_id"]
    if set(deliveries) != set(target_ids):
        raise Denied("Complete scoped PIF target audit required")
    metrics = {**inference["metrics"], "model_revision": metrics["model_revision"]}
    paperless = Paperless(os.environ[registry.paperless_api_env], os.environ[registry.sync_token_env])
    try:
        document = paperless.get_document(prepared.paperless_id)
    finally:
        paperless.close()
    if (
        document is None
        or not eligible(document, domain)
        or document.fingerprint != prepared.fingerprint
        or document.metadata_revision != prepared.metadata_revision
        or domain.route_revision != prepared.route_revision
    ):
        # Live ACL/revision checks already hide stale sources. A late callback
        # must not revoke a newer successfully activated document generation.
        # Canonical retraction remains the reconciler's responsibility.
        raise Denied("Source changed or revoked during PIF execution")
    with connection(domain.dsn()) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (prepared.paperless_id,))
        source = conn.execute(
            "SELECT * FROM documents.sources WHERE id=%s FOR UPDATE", (prepared.source_id,)
        ).fetchone()
        if (
            not source
            or source["content_fingerprint"] != prepared.fingerprint
            or source["metadata_revision"] != prepared.metadata_revision
            or source["route_revision"] != domain.route_revision
            or source["model_key"] != model_key(domain.embedding)
        ):
            raise Denied("Prepared source envelope was superseded")
        if source["requested_pif_run_id"] != run_id:
            raise Denied("PIF delivery was superseded by a newer dispatch")
        namespaces = {target: f"{project}:{pipeline}:{target}" for target in target_ids}
        if execution_profile == "source":
            scans = conn.execute(
                "SELECT namespace,generation,delivery_id FROM public.pif_receipts WHERE namespace=ANY(%s)",
                (list(namespaces.values()),),
            ).fetchall()
            if len(scans) != len(target_ids) or any(
                row["delivery_id"] != "source-scan:" + run_id for row in scans
            ):
                raise Denied("Current source scan receipts required")
            generations = {row["namespace"]: row["generation"] for row in scans}
            suffix = ":source:" + hashlib.sha256(str(prepared.paperless_id).encode()).hexdigest()
            namespaces = {key: value + suffix for key, value in namespaces.items()}
        expected_names = list(namespaces.values())
        receipts = conn.execute(
            "SELECT namespace,generation,delivery_id FROM public.pif_receipts WHERE namespace=ANY(%s)",
            (expected_names,),
        ).fetchall()
        expected_receipts = {namespaces[target]: deliveries[target] for target in target_ids}
        if {row["namespace"]: row["delivery_id"] for row in receipts} != expected_receipts:
            raise Denied("Incomplete PIF delivery receipts")
        # A replay keeps the receipt generation of the original committed
        # transaction. The current run's exact delivery ID/audit above proves
        # that its frozen bytes were re-confirmed under this scan's fence.
        if execution_profile == "source" and any(
            not math.isfinite(row["generation"])
            or int(row["generation"]) != row["generation"]
            or not 1 <= row["generation"] <= generations[row["namespace"].rsplit(":source:", 1)[0]] < 2**53
            for row in receipts
        ):
            raise Denied("Invalid or future source receipt generation")
        unexpected = conn.execute(
            "SELECT EXISTS(SELECT 1 FROM documents.chunks WHERE source_id=%s AND "
            "(pif_project IS DISTINCT FROM %s OR pif_pipeline IS DISTINCT FROM %s)) AS present",
            (prepared.source_id, project, pipeline),
        ).fetchone()["present"]
        if unexpected:
            # A binding change is a reviewed migration, not permission to adopt
            # rows left behind by an unrelated/older pipeline namespace.
            raise Denied("Explicit PIF namespace migration required")
        counts = conn.execute(
            "SELECT count(*) AS chunks,count(*) FILTER (WHERE e.chunk_id IS NOT NULL AND vector_dims(e.embedding)=%s) AS vectors "
            "FROM documents.chunks c LEFT JOIN search.chunk_embeddings e ON e.chunk_id=c.id AND e.model_key=%s "
            "AND e.pif_project=%s AND e.pif_pipeline=%s "
            "WHERE c.source_id=%s AND c.pif_project=%s AND c.pif_pipeline=%s",
            (domain.embedding.dimension, model_key(domain.embedding), project, pipeline,
             prepared.source_id, project, pipeline),
        ).fetchone()
        if counts["chunks"] == 0 or counts["vectors"] != counts["chunks"]:
            raise Denied("Canonical chunk/vector delivery incomplete")
        validate = getattr(adapter(domain.adapter), "pif_evidence_errors", None)
        if not callable(validate):
            raise Denied("Domain adapter must provide its PIF evidence validator")
        invalid = validate(conn, prepared, run_id, project, pipeline)
        if invalid:
            raise Denied("Typed documentary evidence failed SQL verification")
        safe_metrics = {
            k: v for k, v in metrics.items() if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        conn.execute(
            "INSERT INTO ingestion.ai_runs(pif_run_id,paperless_id,source_fingerprint,metadata_revision,model_revision,processor_release,metrics,state) "
            "VALUES(%s,%s,%s,%s,%s,%s,%s,'validated') ON CONFLICT ON CONSTRAINT ai_runs_pkey DO UPDATE SET state='validated',metrics=excluded.metrics",
            (
                run_id,
                prepared.paperless_id,
                prepared.fingerprint,
                prepared.metadata_revision,
                str(metrics.get("model_revision", "unknown")),
                processor_release,
                Jsonb(safe_metrics),
            ),
        )
        conn.execute(
            "UPDATE documents.sources SET state='active',activation_run_id=%s,last_synced_at=now() WHERE id=%s",
            (run_id, prepared.source_id),
        )
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES('pif-delivery','activate','source',%s)",
            (prepared.source_id,),
        )
    set_route(
        registry, domain, prepared.paperless_id, "active", prepared.fingerprint, prepared.metadata_revision
    )
    return {"pif_run_id": run_id, **counts, "activated": True}


def bind_delivery(domain, prepared, *, client, run_id, project):
    """Bind the authenticated execution before work; old callbacks cannot activate."""
    status = client.status(run_id)
    created = status.get("created")
    if (
        status.get("id") != run_id
        or status.get("project") != project
        or type(created) not in (int, float)
        or not math.isfinite(created)
        or status.get("state") in {"failed", "cancelled", "partially_succeeded"}
    ):
        raise Denied("A valid scoped PIF dispatch is required")
    with connection(domain.dsn()) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (prepared.paperless_id,))
        source = conn.execute(
            "SELECT * FROM documents.sources WHERE id=%s FOR UPDATE", (prepared.source_id,)
        ).fetchone()
        if (
            not source
            or source["content_fingerprint"] != prepared.fingerprint
            or source["metadata_revision"] != prepared.metadata_revision
            or source["route_revision"] != prepared.route_revision
            or source["route_revision"] != domain.route_revision
            or source["model_key"] != model_key(domain.embedding)
        ):
            raise Denied("Prepared source was superseded")
        previous = source["requested_pif_created"]
        if previous is not None and (
            created < previous or (created == previous and source["requested_pif_run_id"] != run_id)
        ):
            raise Denied("Stale or ambiguous PIF dispatch")
        conn.execute(
            "UPDATE documents.sources SET requested_pif_run_id=%s,requested_pif_created=%s WHERE id=%s",
            (run_id, created, prepared.source_id),
        )
    return status
