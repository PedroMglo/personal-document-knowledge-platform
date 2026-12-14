-- Apply as the approved PostgreSQL administrator in each PDKP backup database.
-- Required psql variables: backup_database, backup_role, object_owners (JSON array).
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog;
SET LOCAL lock_timeout = '5s';

WITH requested_owners(role_name) AS (SELECT jsonb_array_elements_text(:'object_owners'::jsonb))
SELECT current_database() = :'backup_database'
    AND (SELECT count(*) > 0 FROM requested_owners)
    AND NOT EXISTS (
        SELECT role_name FROM requested_owners
        EXCEPT SELECT rolname FROM pg_roles WHERE rolname <> :'backup_role'
    )
    AND EXISTS (
        SELECT FROM pg_roles r WHERE r.rolname = :'backup_role' AND r.rolcanlogin AND r.rolbypassrls
            AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication)
            AND NOT has_database_privilege(r.oid, current_database(), 'CREATE')
            AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid)
            AND NOT EXISTS (
                SELECT FROM pg_namespace n WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
                    AND has_schema_privilege(r.oid, n.oid, 'CREATE')
            )
            AND NOT EXISTS (
                SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
                    AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
                    AND has_table_privilege(r.oid, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE')
            )
    ) AS safe_backup_target
\gset
\if :safe_backup_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong backup database, unsafe capture role or unregistered object owner'; END $$;
\endif

GRANT CONNECT ON DATABASE :"backup_database" TO :"backup_role";
GRANT EXECUTE ON FUNCTION pg_catalog.pg_control_system() TO :"backup_role";

-- A complete dump keeps the row-security bypass scoped by database and object
-- ACLs. Existing lockable tables need MAINTAIN for the capture's SHARE locks.
WITH schemas AS (
    SELECT oid, nspname FROM pg_namespace WHERE nspname !~ '^pg_' AND nspname <> 'information_schema'
), owners AS (
    SELECT oid, rolname FROM pg_roles
    WHERE rolname IN (SELECT jsonb_array_elements_text(:'object_owners'::jsonb))
)
SELECT format('GRANT USAGE ON SCHEMA %1$I TO %2$I;
               GRANT SELECT ON ALL TABLES IN SCHEMA %1$I TO %2$I;
               GRANT SELECT ON ALL SEQUENCES IN SCHEMA %1$I TO %2$I;', nspname, :'backup_role')
FROM schemas
UNION ALL
SELECT format('GRANT MAINTAIN ON TABLE %I.%I TO %I;', n.nspname, c.relname, :'backup_role')
FROM pg_class c JOIN schemas n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p')
UNION ALL
SELECT format('GRANT SELECT ON LARGE OBJECT %s TO %I;', oid, :'backup_role')
FROM pg_largeobject_metadata
UNION ALL
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %1$I IN SCHEMA %2$I
                   GRANT SELECT, MAINTAIN ON TABLES TO %3$I;
               ALTER DEFAULT PRIVILEGES FOR ROLE %1$I IN SCHEMA %2$I
                   GRANT SELECT ON SEQUENCES TO %3$I;', r.rolname, n.nspname, :'backup_role')
FROM owners r CROSS JOIN schemas n
WHERE has_schema_privilege(r.oid, n.oid, 'CREATE')
UNION ALL
SELECT format('ALTER DEFAULT PRIVILEGES FOR ROLE %I GRANT SELECT ON LARGE OBJECTS TO %I;', rolname, :'backup_role')
FROM owners
\gexec
COMMIT;
