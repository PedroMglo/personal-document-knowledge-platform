-- Home Knowledge Hub / migration 001
-- Execute ONLY inside the dedicated home_knowledge database, as its owner.
-- Never execute against paperless or another existing application DB.
BEGIN;
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS documents;
CREATE SCHEMA IF NOT EXISTS search;
CREATE SCHEMA IF NOT EXISTS ingestion;
CREATE SCHEMA IF NOT EXISTS audit;

CREATE TABLE IF NOT EXISTS core.properties (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS core.rooms (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    property_id uuid NOT NULL REFERENCES core.properties(id),
    slug text NOT NULL UNIQUE CHECK (slug ~ '^[a-z][a-z0-9_]{1,48}$'),
    display_name text NOT NULL,
    schema_name text NOT NULL UNIQUE,
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS rooms_property_idx ON core.rooms(property_id);

-- Global identities remain stable even when an asset moves to another room.
CREATE TABLE IF NOT EXISTS core.assets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id),
    name text NOT NULL,
    category text NOT NULL,
    manufacturer text,
    model text,
    serial_number text,
    acquired_on date,
    warranty_until date,
    attributes jsonb NOT NULL DEFAULT '{}'::jsonb,
    verification_status text NOT NULL DEFAULT 'pending'
        CHECK (verification_status IN ('pending','confirmed','conflict')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS assets_room_category_idx ON core.assets(room_id, category);
CREATE INDEX IF NOT EXISTS assets_name_idx ON core.assets(name);

CREATE TABLE IF NOT EXISTS core.finishes (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id),
    location text NOT NULL, -- e.g. north wall, island worktop, flooring
    material_type text,
    brand text,
    product_reference text,
    color_reference text,
    care_instructions text,
    verification_status text NOT NULL DEFAULT 'pending'
        CHECK (verification_status IN ('pending','confirmed','conflict')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS finishes_room_idx ON core.finishes(room_id);

CREATE TABLE IF NOT EXISTS core.issues (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id),
    asset_id uuid REFERENCES core.assets(id) ON DELETE SET NULL,
    finish_id uuid REFERENCES core.finishes(id) ON DELETE SET NULL,
    title text NOT NULL,
    description text,
    priority text NOT NULL DEFAULT 'normal'
        CHECK (priority IN ('low','normal','high','urgent')),
    state text NOT NULL DEFAULT 'open'
        CHECK (state IN ('open','in_progress','resolved','dismissed')),
    reported_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz
);
CREATE INDEX IF NOT EXISTS issues_room_state_idx ON core.issues(room_id, state);

CREATE TABLE IF NOT EXISTS core.maintenance (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    room_id uuid NOT NULL REFERENCES core.rooms(id), -- location at intervention time
    asset_id uuid REFERENCES core.assets(id) ON DELETE SET NULL,
    issue_id uuid REFERENCES core.issues(id) ON DELETE SET NULL,
    description text NOT NULL,
    performed_on date,
    cost_amount numeric(12,2) CHECK (cost_amount IS NULL OR cost_amount >= 0),
    currency char(3) NOT NULL DEFAULT 'EUR',
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS maintenance_room_date_idx ON core.maintenance(room_id, performed_on DESC);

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

-- Exact, referentially valid links between a document and house entities.
CREATE TABLE IF NOT EXISTS documents.room_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    room_id uuid NOT NULL REFERENCES core.rooms(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, room_id)
);
CREATE TABLE IF NOT EXISTS documents.asset_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    asset_id uuid NOT NULL REFERENCES core.assets(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, asset_id)
);
CREATE TABLE IF NOT EXISTS documents.finish_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    finish_id uuid NOT NULL REFERENCES core.finishes(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, finish_id)
);
CREATE TABLE IF NOT EXISTS documents.issue_links (
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
    issue_id uuid NOT NULL REFERENCES core.issues(id) ON DELETE CASCADE,
    PRIMARY KEY(source_id, issue_id)
);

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

COMMIT;
