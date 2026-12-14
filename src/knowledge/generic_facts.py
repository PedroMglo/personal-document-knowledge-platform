"""Source-authorized documentary facts for domains without a bespoke ontology."""

from .auth import Denied
from .db import connection

CURRENT_INDEX_SOURCE = """
 s.state='active' AND (s.id::text,s.content_fingerprint,s.metadata_revision,s.index_batch_id::text)
     IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[],%s::text[]))
"""


def facts(service, domain, state="confirmed", limit=50, offset=0):
    service.principal.require(domain.id, "read")
    if (
        state not in {"confirmed", "proposed", "conflict", "any"}
        or not 1 <= limit <= 100
        or not 0 <= offset <= 1000
    ):
        raise ValueError("Invalid documentary fact filter or pagination")
    permitted = service.authorized_sources(domain)
    with connection(domain.dsn()) as conn:
        rows = conn.execute(
            "WITH facts AS ("
            "SELECT d.documentary || jsonb_build_object('source_id',s.id,'index_batch_id',d.batch_id) AS fact,"
            "coalesce(r.decision,'proposed') AS state,r.actor AS reviewed_by,r.created_at AS reviewed_at,"
            "s.paperless_id,s.last_synced_at,p.published_at AS created_at,d.entity_id AS id "
            "FROM ingestion.index_documentary_records d "
            "JOIN documents.sources s ON s.index_batch_id=d.batch_id "
            "JOIN ingestion.index_publications p ON p.batch_id=d.batch_id "
            "LEFT JOIN LATERAL (SELECT decision,actor,created_at FROM ingestion.index_documentary_reviews r "
            "WHERE (r.batch_id,r.record_type,r.entity_id)=(d.batch_id,d.record_type,d.entity_id) "
            "ORDER BY created_at DESC,id DESC LIMIT 1) r ON true "
            "WHERE d.record_type='document.fact.v1' AND " + CURRENT_INDEX_SOURCE + ") "
            "SELECT * FROM facts WHERE state IN ('proposed','confirmed','conflict') "
            "AND (%s='any' OR state=%s) ORDER BY created_at,id LIMIT %s OFFSET %s",
            (*service.verified_index_arrays(permitted), state, state, limit, offset),
        ).fetchall()
    for row in rows:
        fact = row.pop("fact")
        fact.pop("state", None)
        row.update(fact)
        row["source"] = service.source_reference(
            domain, row.pop("paperless_id"), row["source_fingerprint"], row.pop("last_synced_at")
        )
        row["verification"] = "documentary_fact_not_physical_confirmation"
        row["physical_confirmation"] = False
        row["untrusted_document_content"] = True
    return rows


def review_fact(service, domain, proposal_id, decision, asset_id=None, resolve_conflict=False, index_batch_id=None):
    service.principal.require(domain.id, "review")
    if asset_id or resolve_conflict or decision not in {"confirm", "reject", "conflict"}:
        raise ValueError("Generic facts require a documentary decision, without inventory adoption")
    if index_batch_id is None:
        raise Denied("Current fact source unavailable or unauthorized")
    permitted = service.authorized_sources(domain)
    with connection(domain.dsn()) as conn:
        proposal = conn.execute(
            "SELECT d.batch_id,d.documentary->'proposed_data' AS proposed_data "
            "FROM ingestion.index_documentary_records d JOIN documents.sources s ON s.index_batch_id=d.batch_id "
            "WHERE d.entity_id=%s AND d.batch_id=%s AND d.record_type='document.fact.v1' AND "
            + CURRENT_INDEX_SOURCE + " FOR UPDATE OF s",
            (proposal_id, index_batch_id, *service.verified_index_arrays(permitted)),
        ).fetchone()
        if not proposal:
            raise Denied("Current fact source unavailable or unauthorized")
        if decision == "confirm" and proposal["proposed_data"].get("documentary_status") in {
            "unknown",
            "conflict",
        }:
            raise ValueError("Resolve unknown or contradictory documentary evidence first")
        state = {"confirm": "confirmed", "reject": "rejected", "conflict": "conflict"}[decision]
        conn.execute(
            "INSERT INTO ingestion.index_documentary_reviews(batch_id,record_type,entity_id,decision,actor) "
            "VALUES(%s,'document.fact.v1',%s,%s,%s)",
            (proposal["batch_id"], proposal_id, state, service.principal.id),
        )
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES(%s,%s,'documentary_fact',%s)",
            (service.principal.id, state, str(proposal_id)),
        )
    return {"state": state, "physical_confirmation": False}
