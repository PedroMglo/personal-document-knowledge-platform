-- Only after executing 001_foundation.sql and scripts/add_room.py
-- Example SQL (select according to your real room slugs)
SELECT id, display_name, schema_name FROM core.rooms ORDER BY display_name;
SELECT id, name, category FROM core.assets ORDER BY name;
SELECT id, nome, categoria, marca, modelo FROM cozinha.equipamentos;
SELECT id, localizacao, material, referencia FROM cozinha.materiais;
SELECT title, reported_at FROM core.issues ORDER BY reported_at DESC;
-- Exact vector search example, after populating model and embeddings:
-- SELECT c.content, s.paperless_id,
--        (e.embedding <=> '[0.1,0.2,...]'::vector) AS cosine_distance
-- FROM search.chunk_embeddings e
-- JOIN documents.chunks c ON c.id=e.chunk_id
-- JOIN documents.sources s ON s.id=c.source_id
-- WHERE e.model_key='your-model-name'
-- ORDER BY e.embedding <=> '[0.1,0.2,...]'::vector LIMIT 10;
