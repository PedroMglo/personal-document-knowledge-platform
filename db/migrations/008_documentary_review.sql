-- Human decisions survive PIF snapshot replacement and never change its output.
-- Binding to run/revision prevents approval from silently carrying to new text.
CREATE TABLE ingestion.documentary_reviews (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
 source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
 record_type text NOT NULL,
 pif_project text NOT NULL,
 pif_pipeline text NOT NULL,
 pif_target text NOT NULL,
 entity_id uuid NOT NULL,
 source_revision text NOT NULL,
 extraction_run_id text NOT NULL,
 decision text NOT NULL CHECK (decision IN ('documentary_confirmed','rejected','conflict')),
 actor text NOT NULL,
 room_id uuid REFERENCES core.rooms(id) ON DELETE SET NULL,
 asset_id uuid REFERENCES core.assets(id) ON DELETE SET NULL,
 finish_id uuid REFERENCES core.finishes(id) ON DELETE SET NULL,
 created_at timestamptz NOT NULL DEFAULT now(),
 CHECK (num_nonnulls(room_id,asset_id,finish_id) <= 1),
 CHECK (decision='documentary_confirmed' OR num_nonnulls(room_id,asset_id,finish_id)=0)
);
CREATE INDEX documentary_reviews_current_idx ON ingestion.documentary_reviews
 (source_id,record_type,pif_project,pif_pipeline,pif_target,entity_id,extraction_run_id,created_at DESC,id DESC);
