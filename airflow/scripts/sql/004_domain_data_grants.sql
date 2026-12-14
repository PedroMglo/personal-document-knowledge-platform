-- Apply as the approved administrator after each database's domain and index migrations.
-- Required psql variables: domain_database, inventory_role, dbt_role, index_role, activator_role.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL lock_timeout = '5s';

SELECT current_database() = :'domain_database' AND count(*) = 4
    AND bool_and(r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
        AND NOT has_schema_privilege(r.oid, 'public', 'CREATE')
        AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid))
    AS safe_domain_target
FROM pg_roles r
WHERE r.rolname IN (:'inventory_role', :'dbt_role', :'index_role', :'activator_role')
\gset
\if :safe_domain_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong domain database or duplicate Airflow role assignment'; END $$;
\endif

CREATE SCHEMA IF NOT EXISTS pdkp_raw;
CREATE SCHEMA IF NOT EXISTS pdkp_raw_staging;
CREATE SCHEMA IF NOT EXISTS pdkp_index_raw;
CREATE SCHEMA IF NOT EXISTS pdkp_index_raw_staging;
CREATE SCHEMA IF NOT EXISTS pdkp_models;

GRANT CONNECT, TEMPORARY ON DATABASE :"domain_database" TO :"inventory_role", :"index_role";
GRANT CONNECT ON DATABASE :"domain_database" TO :"dbt_role", :"activator_role";
GRANT USAGE, CREATE ON SCHEMA pdkp_raw, pdkp_raw_staging TO :"inventory_role";
GRANT USAGE ON SCHEMA documents TO :"inventory_role";
GRANT SELECT (paperless_id, state) ON documents.sources TO :"inventory_role";
GRANT USAGE, CREATE ON SCHEMA pdkp_index_raw, pdkp_index_raw_staging TO :"index_role";
GRANT USAGE, CREATE ON SCHEMA pdkp_models TO :"dbt_role";
GRANT USAGE ON SCHEMA pdkp_raw, pdkp_index_raw TO :"dbt_role";
GRANT USAGE ON SCHEMA pdkp_models TO :"index_role";
GRANT USAGE ON SCHEMA public, documents, search, ingestion, pdkp_models TO :"activator_role";

GRANT SELECT ON ALL TABLES IN SCHEMA pdkp_raw, pdkp_index_raw TO :"dbt_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"inventory_role" IN SCHEMA pdkp_raw GRANT SELECT ON TABLES TO :"dbt_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"index_role" IN SCHEMA pdkp_index_raw GRANT SELECT ON TABLES TO :"dbt_role";
GRANT SELECT ON ALL TABLES IN SCHEMA pdkp_models TO :"index_role", :"activator_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"dbt_role" IN SCHEMA pdkp_models
    GRANT SELECT ON TABLES TO :"index_role", :"activator_role";

GRANT SELECT, INSERT, UPDATE ON documents.sources TO :"activator_role";
GRANT SELECT, INSERT ON search.embedding_models, ingestion.index_publications, ingestion.index_chunks,
    ingestion.index_documentary_records, ingestion.index_documentary_reviews TO :"activator_role";
GRANT SELECT ON ingestion.documentary_review_history TO :"activator_role";
GRANT EXECUTE ON FUNCTION ingestion.carry_documentary_reviews(uuid) TO :"activator_role";
COMMIT;
