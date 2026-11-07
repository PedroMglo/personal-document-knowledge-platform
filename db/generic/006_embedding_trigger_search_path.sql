-- Preserve the restricted caller search_path used by the official PIF writer.
CREATE OR REPLACE FUNCTION search.check_embedding_dimension() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
 IF public.vector_dims(NEW.embedding) !=
    (SELECT dimension FROM search.embedding_models WHERE key=NEW.model_key)
 THEN RAISE EXCEPTION 'Embedding dimension mismatch'; END IF;
 RETURN NEW;
END $$;
