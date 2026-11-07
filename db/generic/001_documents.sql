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
