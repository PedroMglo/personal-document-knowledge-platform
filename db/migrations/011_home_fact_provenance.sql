CREATE TABLE core.fact_source_provenance (
    fact_id uuid PRIMARY KEY REFERENCES core.facts(id) ON DELETE CASCADE,
    proposal_id uuid NOT NULL,
    adopted_value jsonb NOT NULL,
    source_id uuid,
    source_fingerprint text,
    proposal_state text NOT NULL,
    provenance_available boolean NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT now()
);
