"""Knowledge policy/activation around the published PIF SDK.

PIF alone executes connectors, processors, inference, retries and routing. This
reconciler submits a complete domain manifest. The approved PIF execution profile
chooses dataset or source partitioning; Knowledge never executes partial snapshots.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import stat
from contextlib import ExitStack
from dataclasses import asdict
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from psycopg.types.json import Jsonb
from pydantic import Field, model_validator

from .config import Strict
from .contracts import PIFUnavailable
from .db import connection
from .embeddings import model_key
from .indexing import revoke
from .paperless import Paperless, eligible
from .pif_delivery import PreparedSource, activate_delivery, bind_delivery, prepare_source
from .sync import set_route


class Binding(Strict):
    endpoint: str
    token_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]+$")
    token_file: str | None = None
    paperless_token_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]+$")
    project: str = Field(min_length=1, max_length=128)
    pipeline_template: dict
    source_refs_step: int = Field(default=0, ge=0)
    source_refs_argument: str = "source_refs"
    processor_release: str = Field(min_length=1, max_length=128)
    model_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    submission_mode: Literal["registered", "ephemeral"] = "registered"
    ttl_seconds: int = Field(default=86400, ge=60, le=86400)
    verification_token_env: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9_]+$")
    verification_token_file: str | None = None
    template_sha256: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    audit_transport: Literal["project-window", "run-snapshot-v1"] = "project-window"

    @model_validator(mode="after")
    def private_endpoint(self):
        if bool(self.token_env) == bool(self.token_file):
            raise ValueError("Choose exactly one runner credential reference")
        if self.verification_token_env and self.verification_token_file:
            raise ValueError("Choose one verification credential reference")
        for path in [self.token_file, self.verification_token_file]:
            if path and not Path(path).is_absolute():
                raise ValueError("PIF credential file must be an absolute private reference")
        parsed = urlsplit(self.endpoint)
        if (
            parsed.scheme not in {"https", "http"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or (parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1", "localhost"})
        ):
            raise ValueError("PIF requires HTTPS or numeric loopback HTTP")
        template = self.pipeline_template
        if template.get("project_id") != self.project or template.get("api_version") != "pif/pipeline/v2":
            raise ValueError("Reviewed PIF v2 project template required")
        if not 0 <= self.source_refs_step < len(template.get("processors", [])):
            raise ValueError("Invalid prepared-source step")
        if self.submission_mode == "ephemeral" and self.template_sha256 is None:
            raise ValueError("Ephemeral submission requires an approved template hash")
        if self.template_sha256 is not None and hashlib.sha256(
            json.dumps(template, sort_keys=True).encode()).hexdigest() != self.template_sha256:
            raise ValueError("Pipeline template differs from its approved hash")
        return self


class Bindings(Strict):
    version: int = Field(default=1, ge=1, le=1)
    domains: dict[str, Binding]

    @classmethod
    def load(cls):
        value = os.environ.get("KNOWLEDGE_PIF_BINDINGS_FILE")
        if not value:
            raise PIFUnavailable("Published PIF SDK bindings are not configured")
        path = Path(value)
        if path.is_symlink() or path.stat().st_mode & 0o022:
            raise PIFUnavailable("PIF binding configuration must be operator-owned")
        return cls.model_validate(json.loads(path.read_text()))


def dispatch_key(snapshot_fingerprint, latest):
    """Reuse only the latest generation, never an obsolete matching snapshot."""
    if latest and latest["snapshot_fingerprint"] == snapshot_fingerprint:
        return latest["idempotency_key"], latest
    key = hashlib.sha256(
        json.dumps(
            {"snapshot": snapshot_fingerprint, "after": latest["idempotency_key"] if latest else None},
            sort_keys=True,
        ).encode()
    ).hexdigest()
    return key, None


def credential(env_name=None, filename=None):
    """Read a newly rotated token each cycle; no value participates in dispatch hashes."""
    if filename:
        try:
            fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            with os.fdopen(fd) as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
                    raise ValueError("Unsafe credential reference")
                value = stream.read(513).strip()
                if not 32 <= len(value) <= 512 or any(ord(char) < 33 or ord(char) > 126 for char in value):
                    raise ValueError("Invalid credential representation")
                return value
        except (OSError, ValueError, UnicodeError):
            raise PIFUnavailable("Private PIF credential reference unavailable") from None
    return os.environ.get(env_name) if env_name else None


def submit_pipeline(client, binding, pipeline, key):
    """Use only the reviewed submission mode; never fall back or widen scopes."""
    if binding.submission_mode == "ephemeral":
        client.request("POST", "/v1/runs", {
            "api_version": "pif/run/v1", "project_id": binding.project,
            "source_input": {}, "ephemeral": pipeline,
            "ttl_seconds": binding.ttl_seconds, "cleanup_policy": "on_expiry",
            "idempotency_key": key, "mode": "plan",
        })
        return client.submit(ephemeral=pipeline, idempotency_key=key,
                             ttl_seconds=binding.ttl_seconds)
    client.plan(pipeline)
    client.register(pipeline)
    return client.submit(pipeline_ref=f"{pipeline['pipeline_id']}@{pipeline['revision']}",
                         idempotency_key=key, ttl_seconds=binding.ttl_seconds)


def missing_required_archive(domain, documents):
    if domain.processing_profile != "paperless-archive-pages-ai-v1":
        return []
    return [doc for doc in documents if doc.raw.get("has_archive_version") is not True]


class PIFReconciliationFailed(PIFUnavailable):
    """All independent domains were attempted; only sanitized diagnostics escape."""

    def __init__(self, summary):
        self.summary = summary
        super().__init__("One or more PIF domains failed; independent domains were still reconciled")


def reconcile_pif(registry):
    bindings = Bindings.load()
    summary = {"status": "completed", "processed": 0, "pending_pif_runs": 0,
               "pending_sources": 0, "domain_results": {}}
    for domain in registry.domains:
        if not domain.enabled:
            continue
        try:
            result = _reconcile_pif_domain(registry, domain, bindings.domains.get(domain.id))
        except Exception as exc:
            # No raw HTTP/SQL/config exception text, tokens or document content.
            summary["domain_results"][domain.id] = {"state": "failed", "error_code": type(exc).__name__}
        else:
            summary["processed"] += result["processed"]
            summary["pending_pif_runs"] += result["pending_pif_runs"]
            summary["pending_sources"] += result.get("pending_sources", 0)
            summary["domain_results"][domain.id] = {
                "state": "pending" if result["pending_pif_runs"] or result.get("pending_sources") else "completed",
                "processed": result["processed"],
            }
            if result.get("pending_sources"):
                summary["domain_results"][domain.id].update(
                    pending_sources=result["pending_sources"], reason="ArchiveRequired")
    if any(item["state"] == "failed" for item in summary["domain_results"].values()):
        summary["status"] = "partial_failure"
        raise PIFReconciliationFailed(summary)
    if summary["pending_sources"] or summary["pending_pif_runs"]:
        summary["status"] = "pending"
    return summary


def _reconcile_pif_domain(registry, domain, binding):
    try:
        from pif_sdk import PIFClient
    except ImportError:
        raise PIFUnavailable("Install the approved, hash-verified official PIF SDK wheel") from None
    processed = pending = 0
    if binding is None:
        raise PIFUnavailable("Each enabled domain needs an explicit PIF binding")
    token = credential(binding.token_env, binding.token_file)
    source_token = os.environ.get(binding.paperless_token_env)
    if not token or not source_token:
        raise PIFUnavailable("PIF/source service credential unavailable")
    verification_token = credential(binding.verification_token_env, binding.verification_token_file) if (
        binding.verification_token_env or binding.verification_token_file) else token
    if not verification_token:
        raise PIFUnavailable("Configured PIF verification identity unavailable")
    with connection(os.environ[registry.control_dsn_env]) as conn:
        catalog = conn.execute(
            "SELECT enabled,route_revision FROM domains WHERE id=%s", (domain.id,)
        ).fetchone()
    if not catalog or not catalog["enabled"] or catalog["route_revision"] != domain.route_revision:
        raise PIFUnavailable("Domain catalog/configuration must match before dispatch")
    source = Paperless(os.environ[registry.paperless_api_env], source_token)
    try:
        tags = source.tags()
        # Complete listing before treating absent sources as revoked.
        visible = source.objects("documents")
        docs = {}
        for row in visible:
            document = source.get_document(row["id"], tags)
            if document is not None and eligible(document, domain):
                docs[document.id] = document
        with connection(domain.dsn()) as conn:
            known = {r["paperless_id"]: r for r in conn.execute("SELECT * FROM documents.sources")}
        for document_id in known.keys() - docs.keys():
            revoke(domain, document_id)
            set_route(registry, domain, document_id, "revoked")
        unavailable = missing_required_archive(domain, docs.values())
        if unavailable:
            # A format failure is neither absence nor OCR deferral. Preserve PIF
            # partitions, hide these sources, and submit NO truncated snapshot.
            # True revocations above still take precedence after a complete scan.
            for document in unavailable:
                prepare_source(registry, domain, document)
            return {"processed": 0, "pending_pif_runs": 0, "pending_sources": len(unavailable)}
        fingerprint = {
            "domain": domain.model_dump(),
            "binding": binding.model_dump(),
            "sources": [
                [d.id, d.fingerprint, d.metadata_revision, str(known.get(d.id, {}).get("reindex_nonce"))]
                for d in sorted(docs.values(), key=lambda d: d.id)
            ],
        }
        snapshot = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
        with connection(os.environ[registry.control_dsn_env]) as conn:
            latest = conn.execute(
                "SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC,idempotency_key DESC LIMIT 1",
                (domain.id,),
            ).fetchone()
        key, previous = dispatch_key(snapshot, latest)
        with ExitStack() as stack:
            client = stack.enter_context(PIFClient(binding.endpoint, token, binding.project, timeout=30))
            if previous:
                prepared = [PreparedSource(**p) for p in previous["prepared_sources"]]
                run_id = previous["pif_run_id"]
                status = client.status(run_id)
            else:
                prepared = [prepare_source(registry, domain, d) for d in docs.values()]
                pipeline = copy.deepcopy(binding.pipeline_template)
                pipeline["processors"][binding.source_refs_step]["with"][binding.source_refs_argument] = {
                    str(p.paperless_id): p.processor_reference() for p in prepared
                }
                # Immutable revisions; a fresh source/config snapshot gets a
                # new revision without mutating registered old definitions.
                if binding.submission_mode == "registered":
                    pipeline["revision"] = int(key[:12], 16) + 1
                submitted = submit_pipeline(client, binding, pipeline, key)
                run_id = submitted["id"]
                with connection(os.environ[registry.control_dsn_env]) as conn:
                    conn.execute(
                        "UPDATE pif_dispatches SET state='superseded',updated_at=now() WHERE domain_id=%s AND state='pending'",
                        (domain.id,),
                    )
                    conn.execute(
                        "INSERT INTO pif_dispatches(idempotency_key,snapshot_fingerprint,domain_id,project_id,pipeline_id,pif_run_id,prepared_sources,state) VALUES(%s,%s,%s,%s,%s,%s,%s,'pending')",
                        (
                            key,
                            snapshot,
                            domain.id,
                            binding.project,
                            pipeline["pipeline_id"],
                            run_id,
                            Jsonb([asdict(p) for p in prepared]),
                        ),
                    )
                status = submitted
            if status["state"] in {"queued", "running", "retrying", "succeeded"}:
                for prepared_source in prepared:
                    bind_delivery(
                        domain, prepared_source, client=client, run_id=run_id, project=binding.project
                    )
            if status["state"] == "succeeded":
                verifier = client if verification_token == token else stack.enter_context(
                    PIFClient(binding.endpoint, verification_token, binding.project, timeout=30))
                execution_audit = None
                # Per-domain source identity may differ from the archive's
                # global technical sync account. ACLs remain source-specific.
                scoped_registry = registry.model_copy(update={"sync_token_env": binding.paperless_token_env})
                for prepared_source in prepared:
                    current = known.get(prepared_source.paperless_id)
                    if (
                        previous
                        and previous["state"] == "active"
                        and current
                        and current["state"] == "active"
                        and current["activation_run_id"] == run_id
                        and current["content_fingerprint"] == prepared_source.fingerprint
                        and current["metadata_revision"] == prepared_source.metadata_revision
                        and current["model_key"] == model_key(domain.embedding)
                    ):
                        continue
                    if binding.audit_transport == "run-snapshot-v1" and execution_audit is None:
                        if not callable(getattr(verifier, "audit", None)):
                            raise PIFUnavailable("Approved complete PIF audit SDK required")
                        execution_audit = verifier.audit(run_id)
                    activate_delivery(
                        scoped_registry,
                        domain,
                        prepared_source,
                        client=verifier,
                        run_id=run_id,
                        project=binding.project,
                        pipeline=binding.pipeline_template["pipeline_id"],
                        target_ids=[t["id"] for t in binding.pipeline_template["targets"]],
                        processor_release=binding.processor_release,
                        metrics={"model_revision": binding.model_revision},
                        audit_transport=binding.audit_transport,
                        execution_audit=execution_audit,
                        execution_profile=binding.pipeline_template.get("execution", {}).get(
                            "profile", "dataset"
                        ),
                    )
                    processed += 1
                state = "active"
            elif status["state"] in {"failed", "partially_succeeded", "cancelled"}:
                state = "failed"
            else:
                state = "pending"
                pending += 1
            with connection(os.environ[registry.control_dsn_env]) as conn:
                conn.execute(
                    "UPDATE pif_dispatches SET state=%s,error_code=%s,updated_at=now() WHERE idempotency_key=%s",
                    (state, "PIFExecutionFailed" if state == "failed" else None, key),
                )
            if state == "failed":
                raise PIFUnavailable(
                    "PIF execution failed; inspect its sanitized audit and retry through PIF"
                )
    finally:
        source.close()
    return {"processed": processed, "pending_pif_runs": pending}
