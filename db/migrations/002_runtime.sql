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
