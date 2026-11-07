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
