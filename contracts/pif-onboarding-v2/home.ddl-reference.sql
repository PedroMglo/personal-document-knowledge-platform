-- REFERENCE ONLY: existing migrations, not new authorized SQL. DO NOT APPLY as a combined script.
-- Source: db/migrations/001_foundation.sql SHA256=ba372a0cd22e4663ed8da3881b3d98a03bb11ac74a2edd9dd1852d24cec4f158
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

-- Source: db/migrations/002_runtime.sql SHA256=3f02873d10a6dd352b66c5d4efacc397dc2b56b57aa83fe2f3a25b229062282c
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
CREATE TABLE core.asset_movements (
 id bigserial PRIMARY KEY, asset_id uuid NOT NULL REFERENCES core.assets(id),
 from_room_id uuid NOT NULL REFERENCES core.rooms(id),
 to_room_id uuid NOT NULL REFERENCES core.rooms(id), actor text NOT NULL,
 moved_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE core.facts (
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(), entity_id uuid NOT NULL REFERENCES core.assets(id),
 predicate text NOT NULL, value jsonb NOT NULL, proposal_id uuid REFERENCES ingestion.proposals(id),
 state text NOT NULL CHECK(state IN ('confirmed','conflict','outdated')),
 UNIQUE(entity_id,predicate)
);
CREATE OR REPLACE FUNCTION search.check_embedding_dimension() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF vector_dims(NEW.embedding) != (SELECT dimension FROM search.embedding_models WHERE key=NEW.model_key)
 THEN RAISE EXCEPTION 'Embedding dimension mismatch'; END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER embedding_dimension BEFORE INSERT OR UPDATE ON search.chunk_embeddings
 FOR EACH ROW EXECUTE FUNCTION search.check_embedding_dimension();

-- Source: db/migrations/003_documented_ai_entities.sql SHA256=3cba14f0a16eda09afdd822bd79d71db41f6a197a4d394a5b8fcf452b55119ab
-- Domain-owned documentary entities. Separate from physically adopted inventory.
-- PIF supplies controlled snapshot metadata; models never select destinations.
CREATE TABLE core.documented_entities (
 pif_project text NOT NULL,
 pif_pipeline text NOT NULL,
 pif_target text NOT NULL,
 record_type text NOT NULL,
 entity_id uuid NOT NULL,
 source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE CASCADE,
 source_revision text NOT NULL,
 source_hash text NOT NULL CHECK (source_hash ~ '^[a-f0-9]{64}$'),
 paperless_document_id bigint NOT NULL,
 physical_page integer NOT NULL CHECK (physical_page >= 1),
 evidence_quote text NOT NULL CHECK (length(evidence_quote) >= 8),
 evidence_start integer NOT NULL CHECK (evidence_start >= 0),
 evidence_end integer NOT NULL CHECK (evidence_end > evidence_start),
 validation_state text NOT NULL CHECK (validation_state = 'proposed'),
 documentary_status text NOT NULL CHECK (documentary_status IN ('documented','planned','unknown','conflict')),
 extraction_run_id text NOT NULL,
 model_revision text NOT NULL,
 payload jsonb NOT NULL CHECK (jsonb_typeof(payload) = 'object'),
 received_at timestamptz NOT NULL DEFAULT now(),
 PRIMARY KEY (record_type,pif_project,pif_pipeline,pif_target,entity_id)
) PARTITION BY LIST (record_type);

CREATE TABLE core.documented_rooms PARTITION OF core.documented_entities FOR VALUES IN ('home.room.v1');
CREATE TABLE core.documented_materials PARTITION OF core.documented_entities FOR VALUES IN ('home.material.v1');
CREATE TABLE core.documented_equipment PARTITION OF core.documented_entities FOR VALUES IN ('home.equipment.v1');
CREATE TABLE core.documented_energy PARTITION OF core.documented_entities FOR VALUES IN ('home.energy.v1');
CREATE TABLE core.documented_maintenance PARTITION OF core.documented_entities FOR VALUES IN ('home.maintenance.v1');
CREATE TABLE core.documented_relations PARTITION OF core.documented_entities FOR VALUES IN ('home.relation.v1');
CREATE TABLE ingestion.ai_pending_entities PARTITION OF core.documented_entities FOR VALUES IN ('home.proposal.v1');

CREATE INDEX documented_entities_source_idx ON core.documented_entities(source_id,physical_page);
CREATE INDEX documented_entities_room_idx ON core.documented_entities((payload->>'room'));
CREATE INDEX documented_entities_search_idx ON core.documented_entities USING gin (
 to_tsvector('portuguese',coalesce(payload->>'label','') || ' ' || coalesce(payload->>'value','') || ' ' ||
 coalesce(payload->>'model','') || ' ' || coalesce(payload->>'reference',''))
);

-- Domain-owned explicit mappings. Snapshot replacement never deletes human inventory.
CREATE TABLE public.pif_receipts (
 namespace text PRIMARY KEY,
 generation double precision NOT NULL,
 delivery_id text NOT NULL
);

CREATE TABLE ingestion.ai_runs (
 pif_run_id text PRIMARY KEY,
 paperless_id bigint NOT NULL,
 source_fingerprint text NOT NULL,
 metadata_revision text NOT NULL,
 model_revision text NOT NULL,
 processor_release text NOT NULL,
 metrics jsonb NOT NULL DEFAULT '{}'::jsonb,
 state text NOT NULL CHECK (state IN ('pending','validated','failed','superseded')),
 created_at timestamptz NOT NULL DEFAULT now()
);

-- Source: db/migrations/004_pif_index_delivery.sql SHA256=b855d746a105595d1e841cf2d384c00df0d99fadd248801b4e09fcee83af4be0
-- Dedicated PIF snapshot partitions within the existing canonical document index.
ALTER TABLE documents.chunks ADD COLUMN pif_project text;
ALTER TABLE documents.chunks ADD COLUMN pif_pipeline text;
ALTER TABLE documents.chunks ADD COLUMN pif_target text;
ALTER TABLE documents.chunks ADD CONSTRAINT chunks_pif_scope_complete CHECK (
 (pif_project IS NULL AND pif_pipeline IS NULL AND pif_target IS NULL) OR
 (pif_project IS NOT NULL AND pif_pipeline IS NOT NULL AND pif_target IS NOT NULL)
);
CREATE INDEX chunks_pif_snapshot_idx ON documents.chunks(pif_project,pif_pipeline,pif_target);
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_project text;
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_pipeline text;
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_target text;
ALTER TABLE search.chunk_embeddings ADD CONSTRAINT embeddings_pif_scope_complete CHECK (
 (pif_project IS NULL AND pif_pipeline IS NULL AND pif_target IS NULL) OR
 (pif_project IS NOT NULL AND pif_pipeline IS NOT NULL AND pif_target IS NOT NULL)
);
CREATE INDEX embeddings_pif_snapshot_idx ON search.chunk_embeddings(pif_project,pif_pipeline,pif_target);
ALTER TABLE documents.sources ADD CONSTRAINT source_uuid_paperless_identity UNIQUE(id,paperless_id);
ALTER TABLE core.documented_entities ADD CONSTRAINT documented_paperless_identity
 FOREIGN KEY (source_id,paperless_document_id) REFERENCES documents.sources(id,paperless_id);
ALTER TABLE core.documented_entities ADD CONSTRAINT documented_source_revision
 CHECK(source_revision ~ '^[a-f0-9]{64}$');

-- Source: db/migrations/005_pif_activation.sql SHA256=6071fba8878f67b060af59e444605e10d9dfa65fb32e4e7fbd45f3702a983975
ALTER TABLE documents.sources ADD COLUMN activation_run_id text;

-- Source: db/migrations/006_pif_dispatch_fence.sql SHA256=a926db2e11e490fa6dedb985bae98a46e4cbef6b9e0fbeac772f34b977c886fc
ALTER TABLE documents.sources ADD COLUMN requested_pif_run_id text;
ALTER TABLE documents.sources ADD COLUMN requested_pif_created double precision;

-- Source: db/migrations/007_embedding_trigger_search_path.sql SHA256=f5b7b2cdb284b7c2caaf5d332adce1a717a28160580fd631a557061a919a1b58
-- PIF deliberately uses search_path=pg_catalog for SQL writes. Trigger code must
-- resolve the extension function explicitly rather than depend on caller paths.
CREATE OR REPLACE FUNCTION search.check_embedding_dimension() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
 IF public.vector_dims(NEW.embedding) !=
    (SELECT dimension FROM search.embedding_models WHERE key=NEW.model_key)
 THEN RAISE EXCEPTION 'Embedding dimension mismatch'; END IF;
 RETURN NEW;
END $$;

-- Source: db/migrations/008_documentary_review.sql SHA256=1171f54a124b5f472b2509ae655dc7c1959d181e5dbf75df6ef47ea24a3675e7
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

-- Source: db/migrations/009_reindex_nonce.sql SHA256=91c3bdd7f9c9c6a80ae92126c20d73dd0871716b9ded5c8fbbcddfb644901652
ALTER TABLE documents.sources ADD COLUMN reindex_nonce uuid;

-- Source: db/migrations/010_pif_source_partitions.sql SHA256=992dc6e1b41774062cff96715557e0e5663f8b4c157f6a34c60e35a2bf9ced07
-- Additive support for the reviewed PIF 0.5 source protocol. Owner migration.
ALTER TABLE documents.chunks ADD COLUMN pif_source text;
ALTER TABLE search.chunk_embeddings ADD COLUMN pif_source text;
ALTER TABLE core.documented_entities ADD COLUMN pif_source text;
CREATE INDEX chunks_pif_source_idx ON documents.chunks(pif_project,pif_pipeline,pif_target,pif_source);
CREATE INDEX embeddings_pif_source_idx ON search.chunk_embeddings(pif_project,pif_pipeline,pif_target,pif_source);
CREATE INDEX documented_pif_source_idx ON core.documented_entities(pif_project,pif_pipeline,pif_target,pif_source);
-- One PIF execution now covers multiple independent documents; retain old rows.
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
