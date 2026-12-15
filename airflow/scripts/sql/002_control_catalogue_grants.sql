-- Apply as the catalogue owner after db/control/007_airflow_webhook_receipts.sql.
-- Required psql variables: catalogue_database, home_role, personal_role.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog, public;
SET LOCAL lock_timeout = '5s';

SELECT current_database() = :'catalogue_database'
    AND :'home_role' <> :'personal_role'
    AND count(*) = 2
    AND bool_and(r.rolcanlogin AND NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
        AND NOT has_schema_privilege(r.oid, 'public', 'CREATE')
        AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE m.member = r.oid)
        AND NOT EXISTS (
            SELECT FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname IN ('domains', 'document_routes', 'audit_events')
                AND c.relowner = r.oid
        ))
    AS safe_catalogue_roles
FROM pg_roles r
WHERE r.rolname IN (:'home_role', :'personal_role')
\gset
\if :safe_catalogue_roles
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong catalogue database or unsafe Airflow role assignment'; END $$;
\endif

LOCK TABLE public.domains, public.document_routes, public.audit_events IN ACCESS EXCLUSIVE MODE;
WITH target_tables(table_name) AS (VALUES ('domains'), ('document_routes'), ('audit_events')),
     expected_rules(policy_name, role_name, kind) AS (
        VALUES ('pdkp_keep_existing_acl', 'public', 'PERMISSIVE'),
               ('pdkp_airflow_home', :'home_role', 'RESTRICTIVE'),
               ('pdkp_airflow_personal', :'personal_role', 'RESTRICTIVE')
     ),
     current_rules AS (
        SELECT tablename::text, policyname::text, roles::text[], permissive
        FROM pg_policies
        WHERE schemaname = 'public' AND tablename IN (SELECT table_name FROM target_tables)
     ),
     current_tables AS (
        SELECT relrowsecurity, relforcerowsecurity
        FROM pg_class
        WHERE oid IN ('public.domains'::regclass, 'public.document_routes'::regclass, 'public.audit_events'::regclass)
     )
SELECT (
    (NOT EXISTS (SELECT FROM current_rules) AND (SELECT bool_and(NOT relrowsecurity) FROM current_tables))
    OR (
        (SELECT bool_and(relrowsecurity AND NOT relforcerowsecurity) FROM current_tables)
        AND (SELECT count(*) FROM current_rules) = 9
        AND NOT EXISTS (
            SELECT table_name, policy_name, role_name, kind FROM target_tables CROSS JOIN expected_rules
            EXCEPT
            SELECT tablename, policyname, roles[1], permissive FROM current_rules WHERE cardinality(roles) = 1
        )
    )
) AS safe_catalogue_policy
\gset
\if :safe_catalogue_policy
\else
DO $$ BEGIN RAISE EXCEPTION 'Existing catalogue RLS or role bindings require reviewed migration'; END $$;
\endif

-- Existing catalogue clients retain their table grants. The two Airflow logins
-- must also pass their own restrictive rule on every affected table.
WITH tables(table_name, domain_column) AS (
    VALUES ('domains', 'id'), ('document_routes', 'domain_id'), ('audit_events', 'domain_id')
), rules(policy_name, role_name, domain_id) AS (
    VALUES ('pdkp_airflow_home', :'home_role', 'home'), ('pdkp_airflow_personal', :'personal_role', 'personal')
)
SELECT format(
    'DROP POLICY IF EXISTS pdkp_keep_existing_acl ON public.%1$I;
     CREATE POLICY pdkp_keep_existing_acl ON public.%1$I TO PUBLIC USING (true);
     ALTER TABLE public.%1$I ENABLE ROW LEVEL SECURITY;', table_name)
FROM tables
UNION ALL
SELECT format(
    'DROP POLICY IF EXISTS %1$I ON public.%2$I;
     CREATE POLICY %1$I ON public.%2$I AS RESTRICTIVE TO %3$I USING (%4$I = %5$L);',
    policy_name, table_name, role_name, domain_column, domain_id)
FROM tables CROSS JOIN rules
\gexec

GRANT CONNECT ON DATABASE :"catalogue_database" TO :"home_role", :"personal_role";
GRANT USAGE ON SCHEMA public TO :"home_role", :"personal_role";
GRANT SELECT ON public.domains TO :"home_role", :"personal_role";
GRANT UPDATE (last_paperless_scan_at, last_paperless_scan_load_id, last_paperless_scan_route_revision,
    last_paperless_webhook_cutoff)
    ON public.domains TO :"home_role", :"personal_role";
GRANT SELECT, INSERT, UPDATE ON public.document_routes TO :"home_role", :"personal_role";
GRANT INSERT ON public.audit_events TO :"home_role", :"personal_role";
GRANT USAGE ON SEQUENCE public.audit_events_id_seq TO :"home_role", :"personal_role";
COMMIT;
