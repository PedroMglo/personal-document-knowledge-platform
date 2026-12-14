-- Run in the authorized retirement window after documentary review archival.
-- In home, run 008 first. Required variables: domain_database, domain, backup_role, runtime_role.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL search_path = pg_catalog;
SET LOCAL row_security = off;
SET LOCAL lock_timeout = '5s';

SELECT pg_advisory_xact_lock(718205);

SELECT current_database()=:'domain_database' AND :'domain' IN ('home','personal')
    AND ((:'domain'='home')=(to_regclass('core.fact_source_provenance') IS NOT NULL))
    AND to_regclass('documents.airflow_chunks') IS NOT NULL AND to_regclass('search.airflow_embeddings') IS NOT NULL
    AND :'backup_role' NOT IN (current_user, :'runtime_role')
    AND EXISTS (SELECT FROM pg_roles WHERE rolname=:'backup_role' AND rolcanlogin AND rolbypassrls AND NOT rolsuper)
    AND EXISTS (SELECT FROM pg_roles WHERE rolname=:'runtime_role' AND rolcanlogin AND NOT rolsuper)
    AS safe_domain_target,
    :'domain'='home' AS is_home,
    to_regclass('knowledge_history.source_dispatch_history') IS NULL AS move_needed
\gset
\if :safe_domain_target
\else
DO $$ BEGIN RAISE EXCEPTION 'Wrong knowledge domain database or invalid roles'; END $$;
\endif

CREATE SCHEMA IF NOT EXISTS knowledge_history;
GRANT USAGE ON SCHEMA knowledge_history TO :"backup_role";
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
DO $$ BEGIN RAISE EXCEPTION 'Unexpected privileges on the domain archive schema'; END $$;
\endif

CREATE TEMP TABLE archive_tables (
    schema_name text NOT NULL, table_name text PRIMARY KEY
) ON COMMIT DROP;
INSERT INTO pg_temp.archive_tables VALUES
    ('documents','chunks'),('search','chunk_embeddings'),('ingestion','jobs'),
    ('ingestion','documentary_reviews'),('ingestion','ai_runs'),('public','pif_receipts');
\if :is_home
-- 008 preserved the incoming key from core.facts before moving the proposals.
DO $$ BEGIN
    IF to_regclass('knowledge_history.proposals') IS NULL OR to_regclass('ingestion.proposals') IS NOT NULL THEN
        RAISE EXCEPTION 'Archive home proposals with 008 before continuing';
    END IF;
END $$;
INSERT INTO pg_temp.archive_tables VALUES
    ('core','documented_rooms'),('core','documented_materials'),('core','documented_equipment'),
    ('core','documented_energy'),('core','documented_maintenance'),('core','documented_relations'),
    ('ingestion','ai_pending_entities'),('core','documented_entities');
\else
INSERT INTO pg_temp.archive_tables VALUES ('ingestion','proposals');
\endif

\if :move_needed
LOCK TABLE documents.sources, ingestion.documentary_reviews, ingestion.documentary_review_history IN SHARE MODE;

DO $$ BEGIN
    IF EXISTS (
        SELECT FROM ingestion.documentary_reviews r
            LEFT JOIN ingestion.documentary_review_history h ON h.id=r.id
        WHERE (h.original-'created_at',h.created_at) IS DISTINCT FROM (to_jsonb(r)-'created_at',r.created_at)
    ) THEN
        RAISE EXCEPTION 'The native review history does not preserve every prior review';
    END IF;
END $$;

\if :is_home
DO $$ BEGIN
    IF EXISTS (
        SELECT relid FROM pg_partition_tree('core.documented_entities')
        EXCEPT
        SELECT to_regclass(format('%I.%I',schema_name,table_name)) FROM pg_temp.archive_tables
    ) THEN
        RAISE EXCEPTION 'Review unlisted home documentary partitions';
    END IF;
END $$;
\endif

CREATE TABLE knowledge_history.source_dispatch_history (
    source_id uuid PRIMARY KEY,
    paperless_id bigint NOT NULL,
    activation_reference text,
    dispatch_reference text,
    dispatch_created double precision
);
INSERT INTO knowledge_history.source_dispatch_history
SELECT id,paperless_id,activation_run_id,requested_pif_run_id,requested_pif_created
FROM documents.sources
WHERE num_nonnulls(activation_run_id,requested_pif_run_id,requested_pif_created)>0;

DROP VIEW documents.readable_chunks, search.readable_embeddings RESTRICT;
ALTER TABLE documents.sources DROP COLUMN activation_run_id RESTRICT,
    DROP COLUMN requested_pif_run_id RESTRICT, DROP COLUMN requested_pif_created RESTRICT;
DROP TRIGGER embedding_dimension ON search.chunk_embeddings RESTRICT;
DROP TRIGGER pif_receipt_mode_guard ON public.pif_receipts RESTRICT;
DROP FUNCTION search.check_embedding_dimension(), public.pif_receipt_mode_guard() RESTRICT;

SELECT format('ALTER TABLE %I.%I SET SCHEMA knowledge_history;',schema_name,table_name)
FROM pg_temp.archive_tables
ORDER BY table_name='documented_entities',table_name
\gexec
\endif

\if :is_home
INSERT INTO pg_temp.archive_tables VALUES ('ingestion','proposals');
\endif
INSERT INTO pg_temp.archive_tables VALUES ('knowledge_history','source_dispatch_history');

\if :move_needed
-- Record the exact constraints before releasing links from history to mutable
-- live tables. Keep links within the archive and incoming links from live facts.
CREATE TABLE knowledge_history.former_foreign_keys (
    table_name text NOT NULL,
    constraint_name text NOT NULL,
    definition text NOT NULL,
    PRIMARY KEY (table_name, constraint_name)
);
INSERT INTO knowledge_history.former_foreign_keys
SELECT t.table_name,k.conname,pg_get_constraintdef(k.oid)
FROM pg_temp.archive_tables t
JOIN pg_constraint k ON k.conrelid=to_regclass(format('knowledge_history.%I',t.table_name))
JOIN pg_class target ON target.oid=k.confrelid
WHERE k.contype='f' AND k.conparentid=0 AND target.relnamespace<>'knowledge_history'::regnamespace;

SELECT format('ALTER TABLE knowledge_history.%I DROP CONSTRAINT %I RESTRICT;',table_name,constraint_name)
FROM knowledge_history.former_foreign_keys ORDER BY table_name,constraint_name
\gexec
GRANT SELECT, MAINTAIN ON knowledge_history.source_dispatch_history, knowledge_history.former_foreign_keys
    TO :"backup_role";
\endif

INSERT INTO pg_temp.archive_tables VALUES ('knowledge_history','former_foreign_keys');
DO $$ BEGIN
    IF EXISTS (
        SELECT FROM pg_temp.archive_tables
        WHERE to_regclass(format('knowledge_history.%I',table_name)) IS NULL
            OR (schema_name<>'knowledge_history' AND to_regclass(format('%I.%I',schema_name,table_name)) IS NOT NULL)
    ) OR EXISTS (
        SELECT FROM pg_temp.archive_tables t
        JOIN pg_depend d ON d.refobjid=to_regclass(format('knowledge_history.%I',t.table_name))
        WHERE d.refclassid='pg_class'::regclass AND d.classid='pg_rewrite'::regclass
    ) OR EXISTS (
        SELECT FROM pg_temp.archive_tables t
        JOIN pg_trigger g ON g.tgrelid=to_regclass(format('knowledge_history.%I',t.table_name))
        WHERE NOT g.tgisinternal
    ) OR EXISTS (
        SELECT FROM pg_temp.archive_tables t
        JOIN pg_constraint k ON k.conrelid=to_regclass(format('knowledge_history.%I',t.table_name))
        JOIN pg_class target ON target.oid=k.confrelid
        WHERE k.contype='f' AND target.relnamespace<>'knowledge_history'::regnamespace
    ) OR num_nonnulls(to_regclass('documents.readable_chunks'),to_regclass('search.readable_embeddings'),
        to_regprocedure('search.check_embedding_dimension()'),to_regprocedure('public.pif_receipt_mode_guard()'))>0
    OR EXISTS (
        SELECT FROM pg_attribute WHERE attrelid='documents.sources'::regclass AND NOT attisdropped
            AND attname IN ('activation_run_id','requested_pif_run_id','requested_pif_created')
    ) THEN
        RAISE EXCEPTION 'Incomplete archive move or remaining executable dependencies on the history';
    END IF;
END $$;

SELECT bool_and(has_table_privilege(:'backup_role',format('knowledge_history.%I',table_name),'SELECT')
    AND has_table_privilege(:'backup_role',format('knowledge_history.%I',table_name),'MAINTAIN')
    AND NOT has_table_privilege(:'backup_role',format('knowledge_history.%I',table_name),'INSERT,UPDATE,DELETE,TRUNCATE'))
    AS restorable_archive
FROM pg_temp.archive_tables
\gset
\if :restorable_archive
\else
DO $$ BEGIN RAISE EXCEPTION 'The approved backup role lacks read-only capture access to the domain archive'; END $$;
\endif

WITH marker(name) AS (SELECT 'airflow_layout/'||:'domain'||'/retired')
INSERT INTO public.knowledge_migrations(name,checksum)
SELECT name,encode(sha256(convert_to(name,'UTF8')),'hex') FROM marker
ON CONFLICT(name) DO NOTHING;

SELECT count(*)=1 AND bool_and(name='airflow_layout/'||:'domain'||'/retired'
    AND checksum=encode(sha256(convert_to(name,'UTF8')),'hex')) AS retired_layout
FROM public.knowledge_migrations WHERE name LIKE 'airflow_layout/%'
\gset
\if :retired_layout
\else
DO $$ BEGIN RAISE EXCEPTION 'The domain migration ledger has a different Airflow layout'; END $$;
\endif

SELECT count(*) AS archived_objects FROM pg_temp.archive_tables;
COMMIT;
