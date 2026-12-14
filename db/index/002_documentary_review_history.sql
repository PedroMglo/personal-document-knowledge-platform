-- Keep the original human decision even when its extraction is no longer available.
CREATE TABLE ingestion.documentary_review_history (
    id uuid PRIMARY KEY,
    origin_key text NOT NULL CHECK(origin_key ~ '^[0-9a-f]{64}$'),
    source_id uuid NOT NULL,
    paperless_id bigint NOT NULL CHECK(paperless_id > 0),
    record_type text NOT NULL,
    source_fingerprint text NOT NULL,
    decision text NOT NULL CHECK(decision IN ('confirmed','documentary_confirmed','rejected','conflict')),
    actor text NOT NULL,
    created_at timestamptz NOT NULL,
    room_id uuid,
    asset_id uuid,
    finish_id uuid,
    original jsonb NOT NULL CHECK(jsonb_typeof(original) = 'object'),
    evidence jsonb CHECK(jsonb_typeof(evidence) = 'object'),
    paperless_version_id bigint CHECK(paperless_version_id > 0),
    metadata_revision text CHECK(metadata_revision ~ '^[0-9a-f]{64}$'),
    route_revision integer CHECK(route_revision > 0),
    CHECK (num_nonnulls(paperless_version_id, metadata_revision, route_revision) IN (0, 3)),
    CHECK (paperless_version_id IS NULL OR evidence IS NOT NULL)
);
CREATE INDEX documentary_review_history_latest
    ON ingestion.documentary_review_history(source_id, origin_key, created_at DESC, id DESC);

ALTER TABLE ingestion.index_documentary_reviews
    ADD COLUMN history_id uuid REFERENCES ingestion.documentary_review_history(id) ON DELETE RESTRICT;
ALTER TABLE ingestion.index_documentary_reviews ADD CONSTRAINT index_documentary_reviews_history_once
    UNIQUE(batch_id, history_id);

-- Carry decisions only into the first index generation and only when both sides
-- identify a single, byte-equivalent evidence window. A native review always wins.
CREATE FUNCTION ingestion.carry_documentary_reviews(target_batch uuid) RETURNS void
LANGUAGE sql VOLATILE SET search_path = pg_catalog
AS $function$
    WITH publication AS (
        SELECT p.*, s.paperless_id
        FROM ingestion.index_publications p JOIN documents.sources s ON s.id = p.source_id
        WHERE p.batch_id = target_batch AND NOT EXISTS (
            SELECT 1 FROM ingestion.index_publications prior
            WHERE prior.source_id = p.source_id AND prior.batch_id <> p.batch_id
        )
    ), current_decisions AS (
        SELECT DISTINCT ON (h.origin_key) h.*
        FROM ingestion.documentary_review_history h
        JOIN publication p ON p.source_id = h.source_id
        ORDER BY h.origin_key, h.created_at DESC, h.id DESC
    ), candidates AS (
        SELECT r.*, c.physical_page, c.content_sha256,
               CASE WHEN r.record_type = 'document.fact.v1' THEN r.documentary->'proposed_data'
                    ELSE r.documentary->'payload' END AS reviewed_payload,
               CASE WHEN r.record_type = 'document.fact.v1' THEN r.documentary#>>'{evidence,excerpt}'
                    ELSE r.documentary->>'evidence_quote' END AS quote
        FROM ingestion.index_documentary_records r
        JOIN publication p ON p.batch_id = r.batch_id
        JOIN ingestion.index_chunks c ON (c.batch_id, c.chunk_id) = (r.batch_id, r.chunk_id)
    ), matches AS (
        SELECT c.batch_id, c.record_type, c.entity_id, h.id, h.decision, h.actor, h.created_at,
               h.room_id, h.asset_id, h.finish_id,
               count(*) OVER (PARTITION BY h.id) AS targets,
               count(*) OVER (PARTITION BY c.batch_id, c.record_type, c.entity_id) AS decisions
        FROM candidates c
        JOIN publication p ON p.batch_id = c.batch_id
        JOIN current_decisions h ON h.record_type = c.record_type AND h.paperless_id = p.paperless_id
            AND h.paperless_version_id = p.paperless_version_id
            AND h.metadata_revision = p.metadata_revision AND h.route_revision = p.route_revision
            AND h.source_fingerprint = p.content_fingerprint
            AND h.evidence->'page' = to_jsonb(c.physical_page)
            AND h.evidence->>'sha256' = c.content_sha256
            AND h.evidence->>'quote' = c.quote
            AND h.evidence->'payload' = c.reviewed_payload
            AND (c.record_type = 'document.fact.v1' OR (
                h.evidence->'start' = c.documentary->'evidence_start'
                AND h.evidence->'end' = c.documentary->'evidence_end'
            ))
        WHERE (h.decision NOT IN ('confirmed','documentary_confirmed') OR
               coalesce(c.reviewed_payload->>'documentary_status', c.reviewed_payload->>'status') IN ('documented','planned'))
        AND NOT EXISTS (
            SELECT 1 FROM ingestion.index_documentary_reviews native
            WHERE (native.batch_id, native.record_type, native.entity_id) = (c.batch_id, c.record_type, c.entity_id)
            AND native.history_id IS NULL
        )
    )
    INSERT INTO ingestion.index_documentary_reviews (
        batch_id, record_type, entity_id, history_id, decision, actor, created_at, room_id, asset_id, finish_id
    )
    SELECT batch_id, record_type, entity_id, id, decision, actor, created_at, room_id, asset_id, finish_id
    FROM matches WHERE targets = 1 AND decisions = 1
    ON CONFLICT (batch_id, history_id) DO NOTHING;
$function$;
REVOKE EXECUTE ON FUNCTION ingestion.carry_documentary_reviews(uuid) FROM PUBLIC;
