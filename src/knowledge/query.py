from __future__ import annotations

import os
import time

from .auth import Denied, Principal
from .config import Domain, Registry
from .db import connection
from .embeddings import embed, model_key, vector_literal
from .paperless import Paperless, SourceUnavailable, eligible


class QueryService:
    def __init__(self, registry: Registry, principal: Principal):
        self.registry = registry
        self.principal = principal
        self.verified = {}
        self.verified_versions = {}

    def verified_arrays(self, permitted):
        return (
            [str(x) for x in permitted],
            [self.verified[x][0] for x in permitted],
            [self.verified[x][1] for x in permitted],
        )

    def source_reference(self, domain, document_id, fingerprint, indexed_at):
        return {
            "source_system": "paperless-ngx",
            "paperless_document_id": document_id,
            "paperless_version_id": self.verified_versions.get(document_id),
            "target_domain": domain.id,
            "routing_revision": domain.route_revision,
            "source_state": "active",
            "content_fingerprint": fingerprint,
            "sensitivity": domain.sensitivity,
            "indexed_at": indexed_at.isoformat() if indexed_at else None,
        }

    def paperless_url(self, document_id):
        base = (
            os.environ.get(self.registry.paperless_public_env)
            or os.environ[self.registry.paperless_api_env]
        ).rstrip("/")
        return base + f"/documents/{int(document_id)}/details"

    def domain(self, key: str, scope="read") -> Domain:
        self.principal.require(key, scope)
        try:
            domain = self.registry.domain(key)
        except KeyError as exc:
            raise Denied("Domain unavailable") from exc
        with connection(os.environ[self.registry.control_dsn_env]) as conn:
            active = conn.execute("SELECT enabled,route_revision FROM domains WHERE id=%s", (key,)).fetchone()
        if not active or not active["enabled"] or active["route_revision"] != domain.route_revision:
            raise Denied("Domain configuration is no longer active; reload the service configuration")
        return domain

    def domains(self):
        from .adapters import adapter

        with connection(os.environ[self.registry.control_dsn_env]) as conn:
            active = {
                r["id"]: r["route_revision"]
                for r in conn.execute("SELECT id,route_revision FROM domains WHERE enabled=true")
            }

        return [
            {"id": d.id, "capabilities": adapter(d.adapter).capabilities()}
            for d in self.registry.domains
            if d.enabled and d.id in self.principal.domains and active.get(d.id) == d.route_revision
        ]

    def authorized_sources(self, domain: Domain, document_id: int | None = None) -> list:
        # Metadata only before live ACL verification; no chunks/embeddings fetched here.
        with connection(os.environ[self.registry.control_dsn_env]) as conn:
            routes = {
                r["paperless_id"]: r
                for r in conn.execute(
                    "SELECT paperless_id,fingerprint,metadata_revision FROM document_routes "
                    "JOIN domains ON domains.id=document_routes.domain_id "
                    "WHERE domain_id=%s AND state='active' AND enabled=true AND domains.route_revision=%s",
                    (domain.id, domain.route_revision),
                )
            }
        with connection(domain.dsn()) as conn:
            candidates = conn.execute(
                "SELECT id,paperless_id,content_fingerprint,metadata_revision,"
                "route_revision,model_key FROM documents.sources WHERE state='active' "
                "AND sensitivity=%s "
                + ("AND paperless_id=%s " if document_id else "")
                + "ORDER BY paperless_id LIMIT 1001",
                (domain.sensitivity, document_id) if document_id else (domain.sensitivity,),
            ).fetchall()
        if len(candidates) > 1000:
            raise SourceUnavailable(
                "ACL scan limit reached; partition or increase verified deployment capacity"
            )
        token = os.environ.get(self.principal.paperless_token_env)
        if not token:
            raise SourceUnavailable("Source authorization credentials unavailable")
        client = Paperless(os.environ[self.registry.paperless_api_env], token)
        permitted = []
        started = time.monotonic()
        try:
            tags = client.tags()
            for source in candidates:
                if time.monotonic() - started > 20:
                    raise SourceUnavailable("Authorization time budget exceeded")
                route = routes.get(source["paperless_id"])
                if not route or source["route_revision"] != domain.route_revision:
                    continue
                doc = client.get_document(source["paperless_id"], tags)
                if (
                    doc
                    and eligible(doc, domain)
                    and doc.fingerprint == source["content_fingerprint"]
                    and doc.metadata_revision == source["metadata_revision"]
                    and route["fingerprint"] == doc.fingerprint
                    and route["metadata_revision"] == doc.metadata_revision
                    and source["model_key"] == model_key(domain.embedding)
                ):
                    permitted.append(source["id"])
                    self.verified[source["id"]] = (doc.fingerprint, doc.metadata_revision)
                    self.verified_versions[source["paperless_id"]] = doc.version_id
        finally:
            client.close()
        return permitted

    def search(self, key: str, query: str, mode="hybrid", limit=20, offset=0):
        domain = self.domain(key)
        if mode not in {"lexical", "semantic", "hybrid"} or not query.strip() or len(query) > 2000:
            raise ValueError("Invalid search mode or query")
        if not 1 <= limit <= 100 or not 0 <= offset <= 1000:
            raise ValueError("Invalid pagination")
        permitted = self.authorized_sources(domain)
        if not permitted:
            return []
        vector = (
            embed([query], domain.embedding, query=True)[0]
            if mode != "lexical"
            else [1.0] * domain.embedding.dimension
        )
        with connection(domain.dsn()) as conn:
            rows = conn.execute(
                """
                WITH authorized AS MATERIALIZED (
                    SELECT c.id,c.source_id,c.content,c.page_no,c.chunk_no,c.search_text
                    FROM documents.chunks c JOIN documents.sources s ON s.id=c.source_id
                    WHERE s.state='active' AND (s.id::text,s.content_fingerprint,s.metadata_revision)
                        IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[]))
                ), lexical AS (
                    SELECT id,row_number() OVER(ORDER BY ts_rank_cd(search_text,
                        websearch_to_tsquery('portuguese',%s)) DESC,id) AS rank
                    FROM authorized WHERE search_text @@ websearch_to_tsquery('portuguese',%s)
                ), semantic AS (
                    SELECT a.id,row_number() OVER(ORDER BY e.embedding <=> %s::vector,a.id) AS rank
                    FROM authorized a JOIN search.chunk_embeddings e ON e.chunk_id=a.id WHERE e.model_key=%s
                ), scored AS (
                    SELECT a.*,CASE WHEN %s='lexical' THEN coalesce(1.0/(60+l.rank),0)
                        WHEN %s='semantic' THEN coalesce(1.0/(60+v.rank),0)
                        ELSE coalesce(1.0/(60+l.rank),0)+coalesce(1.0/(60+v.rank),0) END AS score
                    FROM authorized a LEFT JOIN lexical l ON l.id=a.id LEFT JOIN semantic v ON v.id=a.id
                ) SELECT c.id,c.content AS excerpt,c.page_no AS page,c.chunk_no,c.score,
                    s.paperless_id AS paperless_document_id,s.content_fingerprint,s.title,s.last_synced_at
                FROM scored c JOIN documents.sources s ON s.id=c.source_id WHERE c.score>0
                ORDER BY c.score DESC,c.id LIMIT %s OFFSET %s
            """,
                (
                    *self.verified_arrays(permitted),
                    query,
                    query,
                    vector_literal(vector),
                    model_key(domain.embedding),
                    mode,
                    mode,
                    limit,
                    offset,
                ),
            ).fetchall()
        for row in rows:
            row["source_url"] = self.paperless_url(row["paperless_document_id"])
            row["verification"] = "source_verified_fact_unreviewed"
            row["untrusted_document_content"] = True
            row["source"] = self.source_reference(
                domain, row["paperless_document_id"], row["content_fingerprint"], row["last_synced_at"]
            )
        return rows

    def evidence(self, key: str, document_id: int):
        domain = self.domain(key)
        permitted = self.authorized_sources(domain, document_id)
        if not permitted:
            raise Denied("Source unavailable or unauthorized")
        with connection(domain.dsn()) as conn:
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            source = conn.execute(
                "SELECT paperless_id,title,content_fingerprint,last_synced_at "
                "FROM documents.sources WHERE id=%s AND content_fingerprint=%s AND metadata_revision=%s AND state='active'",
                (permitted[0], *self.verified[permitted[0]]),
            ).fetchone()
            if not source:
                raise Denied("Source changed during verification; retry")
            source["chunks"] = conn.execute(
                "SELECT chunk_no,content AS excerpt,page_no AS page "
                "FROM documents.chunks WHERE source_id=%s ORDER BY chunk_no LIMIT 100",
                (permitted[0],),
            ).fetchall()
        source["untrusted_document_content"] = True
        source["source_url"] = self.paperless_url(source["paperless_id"])
        source["source"] = self.source_reference(
            domain, source["paperless_id"], source["content_fingerprint"], source["last_synced_at"]
        )
        return source

    def documented_entities(self, key: str, *, kind=None, room=None, query=None, limit=50, offset=0):
        """Retrieve documentary proposals only after live source authorization.

        These records never imply physical installation or human adoption.
        """
        domain = self.domain(key)
        kinds = {"room", "material", "equipment", "energy", "maintenance", "relation", "proposal"}
        if kind is not None and kind not in kinds:
            raise ValueError("Invalid documentary entity kind")
        if not 1 <= limit <= 100 or not 0 <= offset <= 1000:
            raise ValueError("Invalid pagination")
        if query is not None and (not query.strip() or len(query) > 2000):
            raise ValueError("Invalid entity query")
        permitted = self.authorized_sources(domain)
        if not permitted:
            return []
        with connection(domain.dsn()) as conn:
            rows = conn.execute(
                "SELECT e.*,s.content_fingerprint,s.last_synced_at, "
                "r.decision AS human_decision,r.actor AS reviewed_by,r.created_at AS reviewed_at "
                "FROM core.documented_entities e "
                "JOIN documents.sources s ON s.id=e.source_id "
                "LEFT JOIN LATERAL (SELECT decision,actor,created_at FROM ingestion.documentary_reviews r "
                "WHERE r.source_id=e.source_id AND r.entity_id=e.entity_id AND r.record_type=e.record_type "
                "AND r.pif_project=e.pif_project AND r.pif_pipeline=e.pif_pipeline AND r.pif_target=e.pif_target "
                "AND r.source_revision=e.source_revision AND r.extraction_run_id=e.extraction_run_id "
                "ORDER BY created_at DESC,id DESC LIMIT 1) r ON true "
                "JOIN documents.chunks c ON c.source_id=e.source_id AND c.page_no=e.physical_page "
                "AND c.content_hash=e.source_hash "
                "WHERE s.state='active' AND e.source_revision=s.content_fingerprint AND e.extraction_run_id=s.activation_run_id "
                "AND substring(c.content FROM e.evidence_start+1 FOR e.evidence_end-e.evidence_start)=e.evidence_quote "
                "AND (s.id::text,s.content_fingerprint,s.metadata_revision) "
                "IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[])) "
                "AND (%s::text IS NULL OR e.record_type=%s) "
                "AND (%s::text IS NULL OR lower(e.payload->>'room')=lower(%s)) "
                "AND (%s::text IS NULL OR to_tsvector('portuguese',concat_ws(' ',e.payload->>'label',"
                "e.payload->>'value',e.payload->>'manufacturer',e.payload->>'model',e.payload->>'reference')) "
                "@@ websearch_to_tsquery('portuguese',%s)) "
                "ORDER BY e.paperless_document_id,e.physical_page,e.entity_id LIMIT %s OFFSET %s",
                (
                    *self.verified_arrays(permitted),
                    kind,
                    f"home.{kind}.v1",
                    room,
                    room,
                    query,
                    query,
                    limit,
                    offset,
                ),
            ).fetchall()
        for row in rows:
            row["source"] = self.source_reference(
                domain,
                row["paperless_document_id"],
                row.pop("content_fingerprint"),
                row.pop("last_synced_at"),
            )
            row["verification"] = "documentary_proposal_not_physical_confirmation"
            row["untrusted_document_content"] = True
        return rows

    def proposals(self, key: str, limit=50, offset=0):
        domain = self.domain(key, "review")
        from .adapters import adapter

        hook = getattr(adapter(domain.adapter), "documentary_facts", None)
        if callable(hook):
            return hook(self, domain, "any", limit, offset)
        if not 1 <= limit <= 100 or not 0 <= offset <= 1000:
            raise ValueError("Invalid pagination")
        permitted = self.authorized_sources(domain)
        with connection(domain.dsn()) as conn:
            return conn.execute(
                "SELECT p.* FROM ingestion.proposals p JOIN documents.sources s ON s.id=p.source_id "
                "WHERE (s.id::text,s.content_fingerprint,s.metadata_revision) "
                "IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[])) AND s.state='active' "
                "AND p.source_fingerprint=s.content_fingerprint AND p.provenance_available=true "
                "ORDER BY p.created_at,p.id LIMIT %s OFFSET %s",
                (*self.verified_arrays(permitted), limit, offset),
            ).fetchall()
