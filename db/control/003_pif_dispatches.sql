CREATE TABLE pif_dispatches (
 idempotency_key text PRIMARY KEY,
 domain_id text NOT NULL REFERENCES domains(id),
 project_id text NOT NULL,
 pipeline_id text NOT NULL,
 pif_run_id text NOT NULL,
 prepared_sources jsonb NOT NULL,
 state text NOT NULL CHECK(state IN ('pending','active','failed','superseded')),
 error_code text,
 created_at timestamptz NOT NULL DEFAULT now(),
 updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX pif_dispatches_pending_idx ON pif_dispatches(domain_id,state,created_at);
