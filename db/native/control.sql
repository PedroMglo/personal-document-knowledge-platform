CREATE TABLE public.domains (
    id text PRIMARY KEY, database_name text NOT NULL UNIQUE,
    adapter text NOT NULL, route_revision integer NOT NULL,
    configuration jsonb NOT NULL, enabled boolean NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE public.document_routes (
    domain_id text NOT NULL REFERENCES public.domains(id),
    paperless_id bigint NOT NULL,
    state text NOT NULL,
    fingerprint text,
    metadata_revision text,
    checked_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(domain_id,paperless_id)
);

CREATE TABLE public.webhook_hints (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    paperless_id bigint NOT NULL,
    received_at timestamptz NOT NULL DEFAULT now(),
    processed_at timestamptz
);

CREATE TABLE public.audit_events (
    id bigserial PRIMARY KEY,
    actor text NOT NULL,
    action text NOT NULL,
    domain_id text,
    reference text,
    occurred_at timestamptz DEFAULT now()
);
