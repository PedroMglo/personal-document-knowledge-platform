"""One-time cutover reader for human reviews in pre-Airflow database snapshots."""

import json
import sys
from contextlib import closing
from dataclasses import replace

from psycopg2.extras import Json
from sources.pdkp_paperless_inventory import PaperlessReader, digest, source_scope

from .index_activation import catalog, connect, lock_publication

HOME_REVIEWS = """
    SELECT r.id, r.record_type, r.entity_id, r.source_revision AS source_fingerprint, r.extraction_run_id AS run_ref,
           r.decision, r.actor, r.created_at, r.room_id, r.asset_id, r.finish_id, to_jsonb(r) AS original,
           CASE WHEN e.entity_id IS NOT NULL THEN jsonb_build_object(
               'page', e.physical_page, 'sha256', e.source_hash, 'quote', e.evidence_quote,
               'start', e.evidence_start, 'end', e.evidence_end, 'payload', e.payload
           ) END AS evidence,
           EXISTS (
               SELECT 1 FROM documents.chunks c
               WHERE c.source_id = r.source_id AND c.page_no = e.physical_page AND c.content_hash = e.source_hash
                 AND e.paperless_document_id = s.paperless_id
                 AND substring(c.content FROM e.evidence_start+1 FOR e.evidence_end-e.evidence_start) = e.evidence_quote
           ) AS evidence_valid
    FROM ingestion.documentary_reviews r
    JOIN documents.sources s ON s.id = r.source_id
    LEFT JOIN core.documented_entities e ON (e.source_id, e.record_type, e.entity_id, e.source_revision,
        e.extraction_run_id, e.pif_project, e.pif_pipeline, e.pif_target) = (r.source_id, r.record_type,
        r.entity_id, r.source_revision, r.extraction_run_id, r.pif_project, r.pif_pipeline, r.pif_target)
    WHERE r.source_id = %s AND NOT EXISTS (SELECT 1 FROM ingestion.documentary_review_history h WHERE h.id = r.id)
"""

PERSONAL_REVIEWS = """
    SELECT r.id, 'document.fact.v1' AS record_type, r.proposal_id AS entity_id, r.source_fingerprint,
           r.pif_run_id AS run_ref, r.decision, r.actor, r.created_at, NULL::uuid AS room_id,
           NULL::uuid AS asset_id, NULL::uuid AS finish_id, to_jsonb(r) AS original,
           CASE WHEN p.id IS NOT NULL THEN jsonb_build_object(
               'page', p.evidence->'page', 'sha256', p.evidence->>'source_hash', 'quote', p.evidence->>'excerpt',
               'payload', p.proposed_data
           ) END AS evidence,
           EXISTS (
               SELECT 1 FROM documents.chunks c
               WHERE c.source_id = r.source_id AND to_jsonb(c.page_no) = p.evidence->'page'
                 AND c.content_hash = p.evidence->>'source_hash'
                 AND p.evidence->'paperless_document_id' = to_jsonb(s.paperless_id)
                 AND length(p.evidence->>'excerpt') >= 8 AND position(p.evidence->>'excerpt' IN c.content) > 0
                 AND p.provenance_available
           ) AS evidence_valid
    FROM ingestion.documentary_reviews r
    JOIN documents.sources s ON s.id = r.source_id
    LEFT JOIN ingestion.proposals p ON p.source_id = r.source_id AND p.id = r.proposal_id
        AND p.source_fingerprint = r.source_fingerprint AND p.evidence->>'pif_run_id' = r.pif_run_id
        AND p.entity_kind = 'documentary_fact'
    WHERE r.source_id = %s AND NOT EXISTS (SELECT 1 FROM ingestion.documentary_review_history h WHERE h.id = r.id)
"""


def observe_revision(reader, scope, source):
    if (source["state"] != "active" or source["index_batch_id"] is not None
            or source["route_revision"] != scope.route_revision or not source["activation_run_id"]):
        return None
    document = reader.authorized_document(scope, source["paperless_id"], reader.tags())
    if (document is None or document.version_id is None or source["content_fingerprint"] != document.fingerprint
            or source["paperless_version_id"] not in (None, document.version_id)):
        return None
    # The preceding application release hashed the same version envelope before
    # document_type became part of the routing metadata digest.
    previous_fields = {key: value for key, value in document.raw.items() if key != "document_type"}
    previous_revision = replace(document, raw=previous_fields).metadata_revision
    if source["metadata_revision"] not in (previous_revision, document.metadata_revision):
        return None
    return document


def archive_documentary_reviews(*, policy: dict, paperless: dict, database: dict, control_database: dict,
                                control_database_name: str, quiesced: bool) -> dict:
    scope = source_scope(policy)
    queries = {"home": HOME_REVIEWS, "personal": PERSONAL_REVIEWS}
    if quiesced is not True or control_database_name == scope.database or scope.domain_id not in queries:
        raise ValueError("An approved maintenance window and a distinct domain catalogue are required")
    archived = transferable = 0
    with (closing(connect(control_database, control_database_name)) as control,
          closing(connect(database, scope.database)) as domain,
          closing(PaperlessReader(**paperless)) as reader):
        lock_publication(control)
        with control, control.cursor() as cursor:
            catalog(cursor, scope)
        with domain, domain.cursor() as cursor:
            cursor.execute("""
                SELECT DISTINCT r.source_id FROM ingestion.documentary_reviews r
                WHERE NOT EXISTS (SELECT 1 FROM ingestion.documentary_review_history h WHERE h.id = r.id)
                ORDER BY r.source_id
            """)
            identifiers = cursor.fetchall()
        for item in identifiers:
            source_id = item["source_id"]
            with domain, domain.cursor() as cursor:
                cursor.execute("""
                    SELECT paperless_id,paperless_version_id,content_fingerprint,metadata_revision,route_revision,
                           state,index_batch_id,activation_run_id
                    FROM documents.sources WHERE id=%s FOR UPDATE
                """, (source_id,))
                source = cursor.fetchone()
                if source is None:
                    raise ValueError("An original review source disappeared during archive capture")
                cursor.execute(queries[scope.domain_id], (source_id,))
                rows = cursor.fetchall()
                live = observe_revision(reader, scope, source) if any(row["evidence_valid"] for row in rows) else None
                for row in rows:
                    original = row["original"]
                    key = digest([scope.domain_id, str(source_id), row["record_type"], str(row["entity_id"]),
                                  [original.get(name) for name in ("pif_project", "pif_pipeline", "pif_target")]])
                    proof = (live if row["evidence_valid"] and row["run_ref"] == source["activation_run_id"]
                             and row["source_fingerprint"] == source["content_fingerprint"] else None)
                    cursor.execute("""
                        INSERT INTO ingestion.documentary_review_history(id,origin_key,source_id,paperless_id,record_type,
                            source_fingerprint,decision,actor,created_at,room_id,asset_id,finish_id,original,evidence,
                            paperless_version_id,metadata_revision,route_revision)
                        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT(id) DO NOTHING
                    """, (row["id"], key, source_id, source["paperless_id"], row["record_type"], row["source_fingerprint"],
                          row["decision"], row["actor"], row["created_at"], row["room_id"], row["asset_id"], row["finish_id"],
                          Json(original), Json(row["evidence"]) if row["evidence"] is not None else None,
                          proof.version_id if proof else None, proof.metadata_revision if proof else None,
                          scope.route_revision if proof else None))
                    archived += cursor.rowcount
                    if proof:
                        transferable += cursor.rowcount
        with domain, domain.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM ingestion.documentary_reviews r
                WHERE NOT EXISTS (SELECT 1 FROM ingestion.documentary_review_history h WHERE h.id = r.id)
                LIMIT 1
            """)
            if cursor.fetchone() is not None:
                raise ValueError("New documentary reviews appeared during the archive window")
    return {"archived": archived, "eligible_for_matching": transferable}


if __name__ == "__main__":
    try:
        report = archive_documentary_reviews(**json.load(sys.stdin))
    except Exception as error:
        print(f"Documentary review archive failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(report))
