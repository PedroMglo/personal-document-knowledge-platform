CREATE TABLE domains (
    id text PRIMARY KEY, database_name text NOT NULL UNIQUE,
    adapter text NOT NULL, route_revision integer NOT NULL,
    configuration jsonb NOT NULL, enabled boolean NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE document_routes (
    domain_id text NOT NULL REFERENCES domains(id), paperless_id bigint NOT NULL,
    state text NOT NULL, fingerprint text, metadata_revision text,
    checked_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(domain_id,paperless_id)
);
CREATE TABLE sync_runs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), started_at timestamptz NOT NULL DEFAULT now(),
    finished_at timestamptz, status text NOT NULL DEFAULT 'running',
    processed integer NOT NULL DEFAULT 0, error_code text
);
CREATE TABLE outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), idempotency_key text NOT NULL UNIQUE,
    domain_id text NOT NULL REFERENCES domains(id), paperless_id bigint NOT NULL,
    payload jsonb NOT NULL, state text NOT NULL DEFAULT 'pending', attempts integer NOT NULL DEFAULT 0,
    error_code text, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz DEFAULT now()
);
CREATE TABLE webhook_hints (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(), paperless_id bigint NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(), processed_at timestamptz
);
CREATE TABLE audit_events (
    id bigserial PRIMARY KEY, actor text NOT NULL, action text NOT NULL,
    domain_id text, reference text, occurred_at timestamptz DEFAULT now()
);
CREATE INDEX outbox_pending_idx ON outbox(state,created_at);
