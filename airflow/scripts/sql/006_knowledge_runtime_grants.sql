-- Apply as the domain owner, after db/index migrations.
-- Required psql variables: domain_database, runtime_role.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL lock_timeout = '5s';

SELECT current_database() = :'domain_database' AND count(*) = 1
    AND bool_and(r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
        AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid)
        AND NOT has_schema_privilege(r.oid, 'ingestion', 'CREATE')
        AND NOT EXISTS (
            SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'ingestion' AND c.relname IN (
                'index_publications', 'index_chunks', 'index_documentary_records', 'index_documentary_reviews'
            ) AND c.relowner = r.oid
        ))
    AS safe_runtime_target
FROM pg_roles r WHERE r.rolname = :'runtime_role'
\gset
\if :safe_runtime_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong domain database or unsafe Knowledge runtime role'; END $$;
\endif

GRANT USAGE ON SCHEMA documents, search, ingestion TO :"runtime_role";
GRANT SELECT ON documents.airflow_chunks, search.airflow_embeddings, ingestion.index_publications,
    ingestion.index_documentary_records, ingestion.index_documentary_reviews TO :"runtime_role";
GRANT INSERT (batch_id, record_type, entity_id, decision, actor, room_id, asset_id, finish_id)
    ON ingestion.index_documentary_reviews TO :"runtime_role";
SELECT format('GRANT SELECT ON core.fact_source_provenance TO %I', :'runtime_role')
WHERE to_regclass('core.fact_source_provenance') IS NOT NULL
\gexec
COMMIT;
