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
