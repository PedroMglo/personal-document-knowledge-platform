"""Source-authorized documentary facts for domains without a bespoke ontology."""

from .auth import Denied
from .db import connection

REVIEW_JOIN = """
 LEFT JOIN LATERAL (
  SELECT decision,actor,created_at FROM ingestion.documentary_reviews r
  WHERE r.proposal_id=p.id AND r.source_id=p.source_id
    AND r.source_fingerprint=p.source_fingerprint
    AND r.pif_run_id=coalesce(p.evidence->>'pif_run_id','')
  ORDER BY created_at DESC,id DESC LIMIT 1
 ) review ON true
"""
CURRENT_SOURCE = """
 s.state='active' AND p.source_fingerprint=s.content_fingerprint AND p.provenance_available
 AND (s.id::text,s.content_fingerprint,s.metadata_revision)
     IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[]))
 AND (p.pif_project IS NULL OR p.evidence->>'pif_run_id'=s.activation_run_id)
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
            "SELECT p.*,coalesce(review.decision,p.state) AS state,review.actor AS reviewed_by,"
            "review.created_at AS reviewed_at,s.paperless_id,s.last_synced_at FROM ingestion.proposals p "
            "JOIN documents.sources s ON s.id=p.source_id "
            + REVIEW_JOIN
            + " WHERE "
            + CURRENT_SOURCE
            + " AND p.entity_kind='documentary_fact' "
            "AND coalesce(review.decision,p.state) IN ('proposed','confirmed','conflict') "
            "AND (%s='any' OR coalesce(review.decision,p.state)=%s) "
            "ORDER BY p.created_at,p.id LIMIT %s OFFSET %s",
            (*service.verified_arrays(permitted), state, state, limit, offset),
        ).fetchall()
    for row in rows:
        row["source"] = service.source_reference(
            domain, row.pop("paperless_id"), row["source_fingerprint"], row.pop("last_synced_at")
        )
        row["verification"] = "documentary_fact_not_physical_confirmation"
        row["physical_confirmation"] = False
        row["untrusted_document_content"] = True
    return rows


def review_fact(service, domain, proposal_id, decision, asset_id=None, resolve_conflict=False):
    service.principal.require(domain.id, "review")
    if asset_id or resolve_conflict or decision not in {"confirm", "reject", "conflict"}:
        raise ValueError("Generic facts require a documentary decision, without inventory adoption")
    permitted = service.authorized_sources(domain)
    with connection(domain.dsn()) as conn:
        proposal = conn.execute(
            "SELECT p.* FROM ingestion.proposals p JOIN documents.sources s ON s.id=p.source_id "
            "WHERE p.id=%s AND p.entity_kind='documentary_fact' AND " + CURRENT_SOURCE + " FOR UPDATE OF p,s",
            (proposal_id, *service.verified_arrays(permitted)),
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
            "INSERT INTO ingestion.documentary_reviews(source_id,proposal_id,source_fingerprint,pif_run_id,decision,actor) VALUES(%s,%s,%s,%s,%s,%s)",
            (
                proposal["source_id"],
                proposal_id,
                proposal["source_fingerprint"],
                proposal["evidence"].get("pif_run_id", ""),
                state,
                service.principal.id,
            ),
        )
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES(%s,%s,'documentary_fact',%s)",
            (service.principal.id, state, str(proposal_id)),
        )
    return {"state": state, "physical_confirmation": False}
