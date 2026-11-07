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
