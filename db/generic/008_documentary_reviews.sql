-- Separate human decisions from snapshots written by PIF.
CREATE TABLE ingestion.documentary_reviews (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
 proposal_id uuid NOT NULL,
 source_fingerprint text NOT NULL,
 pif_run_id text NOT NULL,
 decision text NOT NULL CHECK(decision IN ('confirmed','rejected','conflict')),
 actor text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX documentary_reviews_current_idx ON ingestion.documentary_reviews
 (proposal_id,source_fingerprint,pif_run_id,created_at DESC,id DESC);
