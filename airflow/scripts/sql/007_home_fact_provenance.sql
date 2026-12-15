-- Run in the drained cutover window as the home migration identity.
-- Required psql variable: home_database.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL lock_timeout = '5s';

SELECT current_database() = :'home_database' AS safe_home_target
\gset
\if :safe_home_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong home database for inventory provenance capture'; END $$;
\endif

LOCK TABLE core.facts, ingestion.proposals IN SHARE MODE;
INSERT INTO core.fact_source_provenance AS archived
    (fact_id,proposal_id,adopted_value,source_id,source_fingerprint,proposal_state,provenance_available)
SELECT f.id,p.id,f.value,p.source_id,p.source_fingerprint,p.state,p.provenance_available
FROM core.facts f JOIN ingestion.proposals p ON p.id=f.proposal_id
ON CONFLICT(fact_id) DO UPDATE SET
    proposal_id=excluded.proposal_id,adopted_value=excluded.adopted_value,source_id=excluded.source_id,
    source_fingerprint=excluded.source_fingerprint,proposal_state=excluded.proposal_state,
    provenance_available=excluded.provenance_available,captured_at=now()
WHERE (archived.proposal_id,archived.adopted_value,archived.source_id,archived.source_fingerprint,
       archived.proposal_state,archived.provenance_available) IS DISTINCT FROM
      (excluded.proposal_id,excluded.adopted_value,excluded.source_id,excluded.source_fingerprint,
       excluded.proposal_state,excluded.provenance_available);

SELECT count(*) FILTER (WHERE f.proposal_id IS NOT NULL) AS proposal_backed_facts,
       count(*) FILTER (WHERE p.proposal_id=f.proposal_id AND p.adopted_value=f.value) AS preserved_provenance
FROM core.facts f LEFT JOIN core.fact_source_provenance p ON p.fact_id=f.id;
COMMIT;
