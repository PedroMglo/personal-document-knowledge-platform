CREATE TABLE ingestion.index_publications (
    batch_id uuid PRIMARY KEY,
    delivery_key text NOT NULL UNIQUE CHECK(delivery_key ~ '^[0-9a-f]{64}$'),
    candidate_load_id text NOT NULL,
    scan_id uuid NOT NULL,
    source_id uuid NOT NULL REFERENCES documents.sources(id) ON DELETE RESTRICT,
    paperless_version_id bigint NOT NULL CHECK(paperless_version_id > 0),
    content_fingerprint text NOT NULL,
    metadata_revision text NOT NULL,
    route_revision integer NOT NULL CHECK(route_revision > 0),
    model_key text NOT NULL REFERENCES search.embedding_models(key),
    processing_profile text NOT NULL,
    chunk_count integer NOT NULL CHECK(chunk_count > 0),
    record_count integer NOT NULL CHECK(record_count >= 0),
    published_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(source_id, batch_id)
);

ALTER TABLE documents.sources ADD COLUMN index_batch_id uuid;
ALTER TABLE documents.sources ADD CONSTRAINT sources_current_index_publication
    FOREIGN KEY(id, index_batch_id) REFERENCES ingestion.index_publications(source_id, batch_id);

CREATE TABLE ingestion.index_chunks (
    batch_id uuid NOT NULL REFERENCES ingestion.index_publications(batch_id),
    chunk_id uuid NOT NULL,
    chunk_no integer NOT NULL CHECK(chunk_no >= 0),
    physical_page integer NOT NULL CHECK(physical_page >= 1),
    content text NOT NULL,
    content_sha256 text NOT NULL CHECK(content_sha256 ~ '^[0-9a-f]{64}$'),
    page_revision text NOT NULL CHECK(page_revision ~ '^[0-9a-f]{64}$'),
    search_text tsvector GENERATED ALWAYS AS (to_tsvector('portuguese'::regconfig, content)) STORED,
    embedding public.vector(1024) NOT NULL,
    PRIMARY KEY(batch_id, chunk_id),
    UNIQUE(batch_id, chunk_no)
);
CREATE INDEX airflow_index_chunks_fts ON ingestion.index_chunks USING gin(search_text);

CREATE TABLE ingestion.index_documentary_records (
    batch_id uuid NOT NULL,
    chunk_id uuid NOT NULL,
    record_type text NOT NULL,
    entity_id uuid NOT NULL,
    documentary jsonb NOT NULL CHECK(jsonb_typeof(documentary) = 'object'),
    PRIMARY KEY(batch_id, record_type, entity_id),
    FOREIGN KEY(batch_id, chunk_id) REFERENCES ingestion.index_chunks(batch_id, chunk_id)
);

CREATE TABLE ingestion.index_documentary_reviews (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    batch_id uuid NOT NULL,
    record_type text NOT NULL,
    entity_id uuid NOT NULL,
    decision text NOT NULL CHECK(
        (record_type = 'document.fact.v1' AND decision IN ('confirmed','rejected','conflict'))
        OR (record_type <> 'document.fact.v1' AND decision IN ('documentary_confirmed','rejected','conflict'))
    ),
    actor text NOT NULL,
    room_id uuid,
    asset_id uuid,
    finish_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (num_nonnulls(room_id, asset_id, finish_id) <= 1),
    CHECK (decision = 'documentary_confirmed' OR num_nonnulls(room_id, asset_id, finish_id) = 0),
    FOREIGN KEY(batch_id, record_type, entity_id)
        REFERENCES ingestion.index_documentary_records(batch_id, record_type, entity_id)
);
CREATE INDEX airflow_index_documentary_reviews_current
    ON ingestion.index_documentary_reviews(batch_id, record_type, entity_id, created_at DESC, id DESC);

CREATE VIEW documents.readable_chunks AS
    SELECT c.id, c.source_id, c.chunk_no, c.page_no, c.content, c.search_text
    FROM documents.chunks AS c
    JOIN documents.sources AS s ON s.id = c.source_id
    WHERE s.index_batch_id IS NULL AND s.state = 'active'
    UNION ALL
    SELECT c.chunk_id, s.id, c.chunk_no, c.physical_page, c.content, c.search_text
    FROM documents.sources AS s
    JOIN ingestion.index_chunks AS c ON c.batch_id = s.index_batch_id
    WHERE s.state = 'active';

CREATE VIEW search.readable_embeddings AS
    SELECT e.chunk_id, c.source_id, e.model_key, e.embedding
    FROM search.chunk_embeddings AS e
    JOIN documents.chunks AS c ON c.id = e.chunk_id
    JOIN documents.sources AS s ON s.id = c.source_id
    WHERE s.index_batch_id IS NULL AND s.state = 'active'
    UNION ALL
    SELECT c.chunk_id, s.id, p.model_key, c.embedding
    FROM documents.sources AS s
    JOIN ingestion.index_publications AS p ON p.batch_id = s.index_batch_id
    JOIN ingestion.index_chunks AS c ON c.batch_id = p.batch_id
    WHERE s.state = 'active';
