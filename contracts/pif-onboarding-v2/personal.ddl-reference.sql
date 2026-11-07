-- REFERENCE ONLY: existing migrations, not new authorized SQL. DO NOT APPLY as a combined script.
-- Source: db/generic/001_documents.sql SHA256=1d810d167c7baef1452c88d64d0141cf8d1b72ff90d1fe98f824651aa91b075b
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS documents;
CREATE SCHEMA IF NOT EXISTS search;
CREATE SCHEMA IF NOT EXISTS ingestion;
CREATE SCHEMA IF NOT EXISTS audit;
-- Do not clone original PDF files here: Paperless is their authoritative archive.
CREATE TABLE IF NOT EXISTS documents.sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    paperless_id bigint NOT NULL UNIQUE,
    paperless_version_id bigint,
    title text NOT NULL,
    content_fingerprint text,
    paperless_modified_at timestamptz,
    last_synced_at timestamptz,
    sensitivity text NOT NULL DEFAULT 'technical'
        CHECK (sensitivity IN ('technical','restricted')),
    state text NOT NULL DEFAULT 'active'
        CHECK (state IN ('active','deleted','excluded'))
);
CREATE INDEX IF NOT EXISTS documents_sources_state_idx ON documents.sources(state);

CREATE TABLE IF NOT EXISTS documents.chunks (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    chunk_no integer NOT NULL CHECK (chunk_no >= 0),
    page_no integer CHECK (page_no >= 1), -- NULL until page mapping is verified
    content text NOT NULL,
    search_text tsvector GENERATED ALWAYS AS (
        to_tsvector('portuguese'::regconfig, coalesce(content, ''))
    ) STORED,
    UNIQUE(source_id, chunk_no)
);
CREATE INDEX IF NOT EXISTS chunks_fts_idx ON documents.chunks USING gin(search_text);
CREATE INDEX IF NOT EXISTS chunks_source_idx ON documents.chunks(source_id);

CREATE TABLE IF NOT EXISTS search.embedding_models (
    key text PRIMARY KEY,
    provider text NOT NULL,
    dimension integer NOT NULL CHECK (dimension BETWEEN 1 AND 2000),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS search.chunk_embeddings (
    chunk_id uuid NOT NULL REFERENCES documents.chunks(id) ON DELETE CASCADE,
    model_key text NOT NULL REFERENCES search.embedding_models(key),
    embedding vector NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(chunk_id, model_key)
);
-- For this small knowledge base, start with exact pgvector search.
-- Add a fixed-dimension partial HNSW expression index only after selecting
-- a model AND measuring enough data to justify approximate indexing.

CREATE TABLE IF NOT EXISTS ingestion.jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    dedupe_key text NOT NULL UNIQUE,
    source_system text NOT NULL DEFAULT 'paperless',
    source_external_id text,
    event_type text NOT NULL,
    status text NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued','running','completed','retry','failed')),
    attempts integer NOT NULL DEFAULT 0,
    error_message text,
    queued_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS jobs_status_idx ON ingestion.jobs(status, queued_at);
CREATE TABLE IF NOT EXISTS ingestion.proposals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id uuid REFERENCES documents.sources(id) ON DELETE SET NULL,
    entity_kind text NOT NULL,
    proposed_data jsonb NOT NULL,
    evidence jsonb NOT NULL DEFAULT '{}'::jsonb,
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending','approved','rejected','superseded')),
    decided_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS proposals_pending_idx ON ingestion.proposals(state, created_at);

CREATE TABLE IF NOT EXISTS audit.events (
    id bigserial PRIMARY KEY,
    actor text NOT NULL,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id text,
    description text,
    occurred_at timestamptz NOT NULL DEFAULT now()
);

-- Source: db/generic/002_runtime.sql SHA256=ed26ca50e1891ddc208fc49e165a4e2f5a4c13e351d6e09f2478690e640b6df9
ALTER TABLE documents.sources DROP CONSTRAINT sources_state_check;
ALTER TABLE documents.sources ADD CONSTRAINT sources_state_check
 CHECK(state IN ('active','deleted','excluded','revoked','trashed','pending'));
ALTER TABLE documents.sources ADD COLUMN metadata_revision text;
ALTER TABLE documents.sources ADD COLUMN route_revision integer NOT NULL DEFAULT 1;
ALTER TABLE documents.sources ADD COLUMN model_key text;
ALTER TABLE documents.sources ADD COLUMN indexed_profile text;
ALTER TABLE documents.sources ALTER COLUMN state SET DEFAULT 'pending';
ALTER TABLE documents.sources ALTER COLUMN sensitivity SET DEFAULT 'restricted';
ALTER TABLE documents.chunks ADD COLUMN content_hash text;
ALTER TABLE ingestion.proposals DROP CONSTRAINT proposals_state_check;
UPDATE ingestion.proposals SET state=CASE state WHEN 'pending' THEN 'proposed'
 WHEN 'approved' THEN 'confirmed' WHEN 'superseded' THEN 'outdated' ELSE state END;
ALTER TABLE ingestion.proposals ALTER COLUMN state SET DEFAULT 'proposed';
ALTER TABLE ingestion.proposals ADD CONSTRAINT proposals_state_check
 CHECK(state IN ('proposed','confirmed','rejected','conflict','outdated'));
ALTER TABLE ingestion.proposals ADD COLUMN proposal_key text UNIQUE;
ALTER TABLE ingestion.proposals ADD COLUMN decided_by text;
ALTER TABLE ingestion.proposals ADD COLUMN source_fingerprint text;
ALTER TABLE ingestion.proposals ADD COLUMN provenance_available boolean NOT NULL DEFAULT true;
CREATE OR REPLACE FUNCTION search.check_embedding_dimension() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF vector_dims(NEW.embedding) != (SELECT dimension FROM search.embedding_models WHERE key=NEW.model_key)
 THEN RAISE EXCEPTION 'Embedding dimension mismatch'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER embedding_dimension BEFORE INSERT OR UPDATE ON search.chunk_embeddings
 FOR EACH ROW EXECUTE FUNCTION search.check_embedding_dimension();

-- Source: db/generic/003_pif_delivery.sql SHA256=0d72efce5c15f3a2148c9e83bb2c1cf133f371ef107cf8fe1a42e00aa795d5e9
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

-- Source: db/generic/004_pif_activation.sql SHA256=6071fba8878f67b060af59e444605e10d9dfa65fb32e4e7fbd45f3702a983975
ALTER TABLE documents.sources ADD COLUMN activation_run_id text;

-- Source: db/generic/005_pif_dispatch_fence.sql SHA256=a926db2e11e490fa6dedb985bae98a46e4cbef6b9e0fbeac772f34b977c886fc
ALTER TABLE documents.sources ADD COLUMN requested_pif_run_id text;
ALTER TABLE documents.sources ADD COLUMN requested_pif_created double precision;

-- Source: db/generic/006_embedding_trigger_search_path.sql SHA256=6c4123cfdfebca052f40cf7bbd42ae95b75cf4b52cdf0a0c377e18ed168244e2
-- Preserve the restricted caller search_path used by the official PIF writer.
CREATE OR REPLACE FUNCTION search.check_embedding_dimension() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
 IF public.vector_dims(NEW.embedding) !=
    (SELECT dimension FROM search.embedding_models WHERE key=NEW.model_key)
 THEN RAISE EXCEPTION 'Embedding dimension mismatch'; END IF;
 RETURN NEW;
END $$;

-- Source: db/generic/007_reindex_nonce.sql SHA256=91c3bdd7f9c9c6a80ae92126c20d73dd0871716b9ded5c8fbbcddfb644901652
ALTER TABLE documents.sources ADD COLUMN reindex_nonce uuid;

-- Source: db/generic/008_documentary_reviews.sql SHA256=453d851c13e74d48a820fdaefcb8a6eb8fe7cd33152a39dd9723c140b49569d4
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

-- Source: db/generic/009_pif_source_partitions.sql SHA256=b239ef00064b88a38395f34fb50647f9eadebedefca1acb03dd9b814d43933b5
-- Domain-neutral source partitions. No home inventory dependency.
ALTER TABLE documents.chunks ADD COLUMN pif_source text;
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_source text;
ALTER TABLE ingestion.proposals ADD COLUMN pif_source text;
CREATE INDEX chunks_pif_source_idx ON documents.chunks(pif_project,pif_pipeline,pif_target,pif_source);
CREATE INDEX embeddings_pif_source_idx ON search.chunk_embeddings(pif_project,pif_pipeline,pif_target,pif_source);
CREATE INDEX proposals_pif_source_idx ON ingestion.proposals(pif_project,pif_pipeline,pif_target,pif_source);
ALTER TABLE ingestion.ai_runs DROP CONSTRAINT ai_runs_pkey;
ALTER TABLE ingestion.ai_runs ADD CONSTRAINT ai_runs_pkey PRIMARY KEY(pif_run_id,paperless_id);
CREATE FUNCTION public.pif_receipt_mode_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF OLD.delivery_id LIKE 'source-scan:%'
    AND (NEW.delivery_id IS NULL OR NEW.delivery_id NOT LIKE 'source-scan:%') THEN
   RAISE EXCEPTION 'pif_receipt_mode_conflict' USING ERRCODE='42501';
 END IF;
 RETURN NEW;
END;
$$;
CREATE TRIGGER pif_receipt_mode_guard BEFORE UPDATE ON public.pif_receipts
FOR EACH ROW EXECUTE FUNCTION public.pif_receipt_mode_guard();
