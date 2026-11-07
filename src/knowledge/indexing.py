from __future__ import annotations

import hashlib

from psycopg.types.json import Jsonb

from .adapters import adapter
from .config import Domain
from .db import connection
from .embeddings import embed, model_key, vector_literal
from .paperless import Document


def chunks(text: str, size: int = 1200, overlap: int = 150) -> list[str]:
    if not 0 <= overlap < size:
        raise ValueError("Invalid chunk overlap")
    # Character offsets, deterministic v1; page attribution intentionally absent.
    return [text[i : i + size] for i in range(0, len(text), size - overlap) if text[i : i + size].strip()]


def revoke(domain: Domain, paperless_id: int, state="revoked"):
    with connection(domain.dsn()) as conn:
        row = conn.execute(
            "UPDATE documents.sources SET state=%s,last_synced_at=now() WHERE paperless_id=%s RETURNING id",
            (state, paperless_id),
        ).fetchone()
        if row:
            conn.execute("DELETE FROM documents.chunks WHERE source_id=%s", (row["id"],))
            conn.execute(
                "UPDATE ingestion.proposals SET provenance_available=false, "
                "state=CASE WHEN state='rejected' THEN state ELSE 'outdated' END WHERE source_id=%s",
                (row["id"],),
            )
            # Confirmed inventory survives; provenance becomes outdated.
            if "inventory" in adapter(domain.adapter).capabilities():
                conn.execute(
                    "UPDATE core.facts SET state='outdated' WHERE proposal_id IN "
                    "(SELECT id FROM ingestion.proposals WHERE source_id=%s)",
                    (row["id"],),
                )
            conn.execute(
                "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES('sync',%s,'source',%s)",
                (state, str(row["id"])),
            )


def index_document(domain: Domain, doc: Document):
    if domain.processing_profile != "paperless-text-v1":
        raise ValueError("This profile requires the approved PIF pipeline; local fallback is forbidden")
    parts = chunks(doc.content)
    if not parts:
        raise ValueError("Paperless has no indexable OCR text")
    vectors = embed(parts, domain.embedding)
    key = model_key(domain.embedding)
    proposals = adapter(domain.adapter).propose(doc.content)
    with connection(domain.dsn()) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s)", (doc.id,))
        conn.execute(
            "INSERT INTO search.embedding_models(key,provider,dimension) VALUES(%s,%s,%s) "
            "ON CONFLICT(key) DO NOTHING",
            (key, domain.embedding.provider, domain.embedding.dimension),
        )
        source = conn.execute(
            "INSERT INTO documents.sources(paperless_id,title,content_fingerprint,sensitivity,state,"
            "metadata_revision,route_revision,model_key,indexed_profile,last_synced_at) "
            "VALUES(%s,%s,%s,%s,'pending',%s,%s,%s,%s,now()) ON CONFLICT(paperless_id) "
            "DO UPDATE SET title=excluded.title,content_fingerprint=excluded.content_fingerprint,"
            "metadata_revision=excluded.metadata_revision,route_revision=excluded.route_revision,"
            "model_key=excluded.model_key,indexed_profile=excluded.indexed_profile,sensitivity=excluded.sensitivity,"
            "state='pending',last_synced_at=now() RETURNING id",
            (
                doc.id,
                doc.title,
                doc.fingerprint,
                domain.sensitivity,
                doc.metadata_revision,
                domain.route_revision,
                key,
                domain.processing_profile,
            ),
        ).fetchone()["id"]
        conn.execute(
            "UPDATE ingestion.proposals SET provenance_available=false, "
            "state=CASE WHEN state='rejected' THEN state ELSE 'outdated' END "
            "WHERE source_id=%s AND source_fingerprint<>%s",
            (source, doc.fingerprint),
        )
        if "inventory" in adapter(domain.adapter).capabilities():
            conn.execute(
                "UPDATE core.facts SET state='outdated' WHERE proposal_id IN "
                "(SELECT id FROM ingestion.proposals WHERE source_id=%s AND provenance_available=false)",
                (source,),
            )
        conn.execute("DELETE FROM documents.chunks WHERE source_id=%s", (source,))
        for number, (part, vector) in enumerate(zip(parts, vectors, strict=True)):
            chunk_id = conn.execute(
                "INSERT INTO documents.chunks(source_id,chunk_no,content,content_hash) "
                "VALUES(%s,%s,%s,%s) RETURNING id",
                (source, number, part, hashlib.sha256(part.encode()).hexdigest()),
            ).fetchone()["id"]
            conn.execute(
                "INSERT INTO search.chunk_embeddings(chunk_id,model_key,embedding) VALUES(%s,%s,%s::vector)",
                (chunk_id, key, vector_literal(vector)),
            )
        for proposal in proposals:
            proposal_key = hashlib.sha256(f"{doc.id}:{doc.fingerprint}:{proposal.key}".encode()).hexdigest()
            conn.execute(
                "INSERT INTO ingestion.proposals(source_id,entity_kind,proposed_data,evidence,"
                "proposal_key,source_fingerprint) VALUES(%s,%s,%s,%s,%s,%s) "
                "ON CONFLICT(proposal_key) DO UPDATE SET provenance_available=true, "
                "state=CASE WHEN ingestion.proposals.state='outdated' THEN 'proposed' ELSE ingestion.proposals.state END",
                (
                    source,
                    proposal.entity_kind,
                    Jsonb(proposal.data),
                    Jsonb(
                        {
                            "paperless_document_id": doc.id,
                            "content_fingerprint": doc.fingerprint,
                            "excerpt": proposal.excerpt,
                            "page": None,
                            "verified": True,
                        }
                    ),
                    proposal_key,
                    doc.fingerprint,
                ),
            )
        conn.execute("UPDATE documents.sources SET state='active' WHERE id=%s", (source,))
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) "
            "VALUES('local-indexer','activate','source',%s)",
            (str(source),),
        )
