CREATE VIEW documents.airflow_chunks AS
    SELECT c.chunk_id AS id, s.id AS source_id, c.chunk_no, c.physical_page AS page_no, c.content, c.search_text
    FROM documents.sources AS s
    JOIN ingestion.index_chunks AS c ON c.batch_id = s.index_batch_id
    WHERE s.state = 'active';

CREATE VIEW search.airflow_embeddings AS
    SELECT c.chunk_id, s.id AS source_id, p.model_key, c.embedding
    FROM documents.sources AS s
    JOIN ingestion.index_publications AS p ON p.batch_id = s.index_batch_id
    JOIN ingestion.index_chunks AS c ON c.batch_id = p.batch_id
    WHERE s.state = 'active';
