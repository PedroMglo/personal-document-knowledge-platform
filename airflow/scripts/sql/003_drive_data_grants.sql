-- Apply as the approved provisioning administrator after 001_drive_publications.sql.
-- Required psql variables: drive_database, inventory_role, publisher_role.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL lock_timeout = '5s';

SELECT current_database() = :'drive_database' AND count(*) = 2
    AND bool_and(r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
        AND NOT has_schema_privilege(r.oid, 'public', 'CREATE')
        AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid))
    AS safe_drive_target
FROM pg_roles r
WHERE r.rolname IN (:'inventory_role', :'publisher_role')
\gset
\if :safe_drive_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong Drive database or duplicate Airflow role assignment'; END $$;
\endif

CREATE SCHEMA IF NOT EXISTS pdkp_raw;
CREATE SCHEMA IF NOT EXISTS pdkp_raw_staging;
GRANT CONNECT, TEMPORARY ON DATABASE :"drive_database" TO :"inventory_role";
GRANT CONNECT ON DATABASE :"drive_database" TO :"publisher_role";
GRANT USAGE, CREATE ON SCHEMA pdkp_raw, pdkp_raw_staging TO :"inventory_role";
GRANT USAGE ON SCHEMA pdkp_raw, pdkp_archive TO :"publisher_role";
-- Include the first inventory table and any objects recreated by its dlt owner.
GRANT SELECT ON ALL TABLES IN SCHEMA pdkp_raw TO :"publisher_role";
ALTER DEFAULT PRIVILEGES FOR ROLE :"inventory_role" IN SCHEMA pdkp_raw
    GRANT SELECT ON TABLES TO :"publisher_role";
GRANT SELECT, INSERT, UPDATE (task_uuid, finalizing_root_id, root_id, version_id, completed_at)
    ON pdkp_archive.drive_publications TO :"publisher_role";
COMMIT;
