CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public;

CREATE SCHEMA documents;
CREATE SCHEMA search;
CREATE SCHEMA ingestion;
CREATE SCHEMA audit;

CREATE TABLE documents.sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    paperless_id bigint NOT NULL UNIQUE,
    paperless_version_id bigint,
    title text NOT NULL,
    content_fingerprint text,
    paperless_modified_at timestamptz,
    last_synced_at timestamptz,
    sensitivity text NOT NULL DEFAULT 'restricted' CHECK (sensitivity IN ('technical','restricted')),
    state text NOT NULL DEFAULT 'pending'
        CHECK (state IN ('active','deleted','excluded','revoked','trashed','pending')),
    metadata_revision text,
    route_revision integer NOT NULL DEFAULT 1,
    model_key text,
    indexed_profile text,
    reindex_nonce uuid
);
CREATE INDEX documents_sources_state_idx ON documents.sources(state);

CREATE TABLE search.embedding_models (
    key text PRIMARY KEY,
    provider text NOT NULL,
    dimension integer NOT NULL CHECK (dimension BETWEEN 1 AND 2000),
    active boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE audit.events (
    id bigserial PRIMARY KEY,
    actor text NOT NULL,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id text,
    description text,
    occurred_at timestamptz NOT NULL DEFAULT now()
);
