-- Run in the authorized retirement window after 007 and after checking PDKP cutover evidence.
-- Required psql variables: home_database, backup_role, runtime_role.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog;
SET LOCAL row_security = off;
SET LOCAL lock_timeout = '5s';

SELECT current_database() = :'home_database'
    AND to_regclass('core.fact_source_provenance') IS NOT NULL
    AND num_nonnulls(to_regclass('ingestion.proposals'),to_regclass('knowledge_history.proposals')) = 1
    AND :'backup_role' NOT IN (current_user, :'runtime_role')
    AND EXISTS (SELECT FROM pg_roles WHERE rolname=:'backup_role' AND rolcanlogin AND rolbypassrls AND NOT rolsuper)
    AND EXISTS (SELECT FROM pg_roles WHERE rolname=:'runtime_role' AND rolcanlogin AND NOT rolsuper)
    AS safe_home_target,
    to_regclass('ingestion.proposals') IS NOT NULL AS move_needed
\gset
\if :safe_home_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong home database, ambiguous proposals or invalid roles'; END $$;
\endif

LOCK TABLE core.facts, core.fact_source_provenance IN SHARE MODE;

CREATE SCHEMA IF NOT EXISTS knowledge_history;
GRANT USAGE ON SCHEMA knowledge_history TO :"backup_role";

-- Check the effective runtime privileges, including membership or a predefined
-- role, as well as schema grants to identities outside the archive and backup.
SELECT EXISTS (
    SELECT FROM pg_namespace n WHERE n.nspname='knowledge_history' AND n.nspowner=current_user::regrole
        AND NOT EXISTS (
            SELECT FROM aclexplode(n.nspacl) a WHERE a.grantee<>n.nspowner
                AND (a.grantee<>:'backup_role'::regrole OR a.privilege_type<>'USAGE' OR a.is_grantable)
        )
) AND NOT has_schema_privilege(:'runtime_role','knowledge_history','USAGE,CREATE') AS private_archive
\gset
\if :private_archive
\else
DO $$ BEGIN RAISE EXCEPTION 'Unexpected privileges on the home archive schema'; END $$;
\endif

\if :move_needed
ALTER TABLE ingestion.proposals SET SCHEMA knowledge_history;
\else
LOCK TABLE knowledge_history.proposals IN SHARE MODE;
\endif

DO $$
DECLARE
    archive_table regclass := 'knowledge_history.proposals'::regclass;
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_constraint k
        JOIN pg_attribute f ON f.attrelid=k.conrelid AND f.attname='proposal_id' AND NOT f.attisdropped
        JOIN pg_attribute p ON p.attrelid=k.confrelid AND p.attname='id' AND NOT p.attisdropped
        WHERE k.contype='f' AND k.convalidated AND k.conrelid='core.facts'::regclass AND k.confrelid=archive_table
            AND k.conkey=ARRAY[f.attnum] AND k.confkey=ARRAY[p.attnum]
    ) THEN
        RAISE EXCEPTION 'The facts foreign key does not reference the archived proposals';
    END IF;
    IF EXISTS (
        SELECT FROM pg_depend d
        WHERE d.refclassid='pg_class'::regclass AND d.refobjid=archive_table AND d.classid='pg_rewrite'::regclass
    ) OR EXISTS (
        SELECT FROM pg_trigger WHERE tgrelid=archive_table AND NOT tgisinternal
    ) THEN
        RAISE EXCEPTION 'Review remaining views, rules or user triggers on the proposals before archiving';
    END IF;
    IF EXISTS (
        SELECT FROM core.facts f
            JOIN knowledge_history.proposals p ON p.id=f.proposal_id
            LEFT JOIN core.fact_source_provenance captured ON captured.fact_id=f.id
        WHERE (captured.proposal_id,captured.adopted_value,captured.source_id,captured.source_fingerprint,
               captured.proposal_state,captured.provenance_available) IS DISTINCT FROM
              (p.id,f.value,p.source_id,p.source_fingerprint,p.state,p.provenance_available)
    ) THEN
        RAISE EXCEPTION 'Preserved provenance must match every adopted proposal before archiving';
    END IF;
END $$;

SELECT has_schema_privilege(:'backup_role','knowledge_history','USAGE')
   AND has_table_privilege(:'backup_role','knowledge_history.proposals','SELECT')
   AND has_table_privilege(:'backup_role','knowledge_history.proposals','MAINTAIN')
   AND NOT has_table_privilege(:'backup_role','knowledge_history.proposals','INSERT,UPDATE,DELETE,TRUNCATE')
   AS restorable_archive
\gset
\if :restorable_archive
\else
DO $$ BEGIN RAISE EXCEPTION 'The approved backup role lacks read-only capture access to archived proposals'; END $$;
\endif

SELECT (SELECT count(*) FROM knowledge_history.proposals) AS archived_proposals,
       (SELECT count(*) FROM core.facts WHERE proposal_id IS NOT NULL) AS proposal_backed_facts;
COMMIT;
