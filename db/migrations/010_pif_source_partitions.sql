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
