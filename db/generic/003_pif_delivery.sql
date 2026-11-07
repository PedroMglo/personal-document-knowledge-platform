-- Common documentary PIF integration: no house tables or concepts.
ALTER TABLE documents.chunks ADD COLUMN pif_project text;
ALTER TABLE documents.chunks ADD COLUMN pif_pipeline text;
ALTER TABLE documents.chunks ADD COLUMN pif_target text;
CREATE INDEX chunks_pif_snapshot_idx ON documents.chunks(pif_project,pif_pipeline,pif_target);
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_project text;
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_pipeline text;
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_target text;
CREATE INDEX embeddings_pif_snapshot_idx ON search.chunk_embeddings(pif_project,pif_pipeline,pif_target);
ALTER TABLE ingestion.proposals ADD COLUMN pif_project text;
ALTER TABLE ingestion.proposals ADD COLUMN pif_pipeline text;
ALTER TABLE ingestion.proposals ADD COLUMN pif_target text;
CREATE TABLE public.pif_receipts (
 namespace text PRIMARY KEY,generation double precision NOT NULL,delivery_id text NOT NULL
);
CREATE TABLE ingestion.ai_runs (
 pif_run_id text PRIMARY KEY,paperless_id bigint NOT NULL,
 source_fingerprint text NOT NULL,metadata_revision text NOT NULL,
 model_revision text NOT NULL,processor_release text NOT NULL,
 metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
 state text NOT NULL CHECK(state IN ('pending','validated','failed','superseded')),
 created_at timestamptz NOT NULL DEFAULT now()
);
