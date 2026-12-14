import json
import os
import subprocess
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge.db import migrate
from knowledge.home import AIRFLOW_AUTHORIZED_FACTS

ROOT = Path(__file__).resolve().parents[2]
SQL = ROOT / "airflow/scripts/sql"
BACKUP = "pdkp_test_history_backup"
RUNTIME = "pdkp_test_history_api"
READER = "pdkp_test_history_legacy"
HOME = "cutover_home_archive"
RESTORED = "cutover_home_restored"
FINGERPRINT = "a" * 64
METADATA = "b" * 64


def run_sql(dsn, filename, **variables):
    flags = [f"--set={name}={value}" for name, value in variables.items()]
    return subprocess.run(
        ["psql", "-X", "--dbname", dsn, *flags, "--file", SQL / filename],
        capture_output=True, text=True, timeout=30, check=False,
    )


def assert_fact_and_archive(home_dsn, accessible):
    with psycopg.connect(make_conninfo(home_dsn, user=RUNTIME)) as conn:
        rows = conn.execute(AIRFLOW_AUTHORIZED_FACTS + "SELECT predicate FROM authorized_facts ORDER BY predicate",
                            ([str(UUID(int=5))], [FINGERPRINT], [METADATA], [str(UUID(int=6))])).fetchall()
        assert [row[0] for row in rows] == accessible
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT id FROM knowledge_history.proposals")
    with psycopg.connect(make_conninfo(home_dsn, user=READER)) as conn, pytest.raises(
        psycopg.errors.InsufficientPrivilege
    ):
        conn.execute("SELECT id FROM knowledge_history.proposals")
    with psycopg.connect(make_conninfo(home_dsn, user=BACKUP)) as conn:
        conn.execute("LOCK TABLE ONLY knowledge_history.proposals IN SHARE MODE NOWAIT")
        rows = conn.execute("SELECT proposed_data FROM knowledge_history.proposals ORDER BY id").fetchall()
        assert rows == [({"value": "original"},), ({"value": "unadopted"},)]
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("UPDATE knowledge_history.proposals SET proposed_data='{}'")


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("PDKP_CUTOVER_FIXTURE") != "yes", reason="Disposable PostgreSQL required")
def test_archived_proposals_keep_fact_reference_permissions_and_native_backup(tmp_path):
    admin = os.environ["PDKP_CUTOVER_DSN"]
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {HOME} TEMPLATE template0")
        conn.execute(f"CREATE DATABASE {RESTORED} TEMPLATE template0")
        conn.execute(f"CREATE ROLE {BACKUP} LOGIN BYPASSRLS")
        conn.execute(f"CREATE ROLE {RUNTIME} LOGIN")
        conn.execute(f"CREATE ROLE {READER} LOGIN")
    home_dsn = make_conninfo(**(conninfo_to_dict(admin) | {"dbname": HOME}))
    restore_dsn = make_conninfo(home_dsn, dbname=RESTORED)
    paths = sorted((ROOT / "db/migrations").glob("*.sql")) + sorted((ROOT / "db/index").glob("*.sql"))
    migrate(home_dsn, HOME, paths)
    with psycopg.connect(home_dsn) as conn:
        owner = conn.execute("SELECT current_user").fetchone()[0]
        original_oid = conn.execute("SELECT 'ingestion.proposals'::regclass::oid").fetchone()[0]
        conn.execute(f"GRANT USAGE ON SCHEMA core, documents TO {RUNTIME}")
        conn.execute(f"GRANT SELECT ON core.facts, documents.sources TO {RUNTIME}")
        conn.execute(f"GRANT USAGE ON SCHEMA ingestion TO {READER}")
        conn.execute(f"GRANT SELECT ON ingestion.proposals TO {READER}")
        conn.execute("""
            INSERT INTO core.properties(id,name) VALUES ('00000000-0000-0000-0000-000000000001','Fixture');
            INSERT INTO core.rooms(id,property_id,slug,display_name,schema_name)
            VALUES ('00000000-0000-0000-0000-000000000002','00000000-0000-0000-0000-000000000001',
                    'room','Room','room');
            INSERT INTO core.assets(id,room_id,name,category)
            VALUES ('00000000-0000-0000-0000-000000000003','00000000-0000-0000-0000-000000000002','Asset','fixture');
            INSERT INTO search.embedding_models(key,provider,dimension) VALUES ('fixture','ollama',1024)
        """)
        conn.execute("""
            INSERT INTO documents.sources(id,paperless_id,paperless_version_id,title,content_fingerprint,metadata_revision)
            VALUES (%s,5,5,'Fixture',%s,%s)
        """, (UUID(int=5), FINGERPRINT, METADATA))
        conn.execute("""
            INSERT INTO ingestion.index_publications(batch_id,delivery_key,candidate_load_id,scan_id,
                source_id,paperless_version_id,content_fingerprint,metadata_revision,route_revision,
                model_key,processing_profile,chunk_count,record_count)
            VALUES (%s,repeat('c',64),'fixture',%s,%s,5,%s,%s,1,'fixture','fixture',1,0)
        """, (UUID(int=6), UUID(int=7), UUID(int=5), FINGERPRINT, METADATA))
        conn.execute("UPDATE documents.sources SET state='active',index_batch_id=%s", (UUID(int=6),))
        conn.execute("""
            INSERT INTO ingestion.proposals(id,source_id,source_fingerprint,entity_kind,proposed_data,state)
            VALUES (%s,%s,%s,'fixture','{"value":"original"}','confirmed'),
                   (%s,%s,%s,'fixture','{"value":"unadopted"}','proposed')
        """, (UUID(int=8), UUID(int=5), FINGERPRINT, UUID(int=9), UUID(int=5), FINGERPRINT))
        conn.execute("""
            INSERT INTO core.facts(entity_id,predicate,value,proposal_id,state)
            VALUES (%s,'adopted','"original"',%s,'confirmed'),(%s,'manual','"manual"',NULL,'confirmed')
        """, (UUID(int=3), UUID(int=8), UUID(int=3)))
    result = run_sql(home_dsn, "005_backup_capture_grants.sql", backup_database=HOME, backup_role=BACKUP,
                     object_owners=json.dumps([owner]))
    assert result.returncode == 0, result.stderr
    result = run_sql(home_dsn, "006_knowledge_runtime_grants.sql", domain_database=HOME, runtime_role=RUNTIME)
    assert result.returncode == 0, result.stderr

    def archive(database=HOME):
        return run_sql(home_dsn, "008_home_archive_proposals.sql", home_database=database, runtime_role=RUNTIME,
                       backup_role=BACKUP)

    result = archive(RESTORED)
    assert result.returncode and "Wrong home database" in result.stderr
    result = archive()
    assert result.returncode and "Preserved provenance must match" in result.stderr
    with psycopg.connect(home_dsn) as conn:
        assert conn.execute("SELECT to_regnamespace('knowledge_history')").fetchone() == (None,)
        conn.execute("CREATE VIEW ingestion.fixture_proposals AS SELECT id FROM ingestion.proposals")
    result = run_sql(home_dsn, "007_home_fact_provenance.sql", home_database=HOME)
    assert result.returncode == 0, result.stderr
    result = archive()
    assert result.returncode and "Review remaining views" in result.stderr
    with psycopg.connect(home_dsn) as conn:
        assert conn.execute("SELECT 'ingestion.proposals'::regclass::oid").fetchone()[0] == original_oid
        conn.execute("DROP VIEW ingestion.fixture_proposals")
        conn.execute("CREATE SCHEMA knowledge_history")
        conn.execute(f"GRANT USAGE ON SCHEMA knowledge_history TO {RUNTIME}")
    result = archive()
    assert result.returncode and "Unexpected privileges" in result.stderr
    with psycopg.connect(home_dsn) as conn:
        assert conn.execute("SELECT 'ingestion.proposals'::regclass::oid").fetchone()[0] == original_oid
        conn.execute(f"REVOKE USAGE ON SCHEMA knowledge_history FROM {RUNTIME}")
    result = archive()
    assert result.returncode == 0, result.stderr
    result = archive()
    assert result.returncode == 0, result.stderr
    with psycopg.connect(home_dsn) as conn:
        assert conn.execute("""
            SELECT to_regclass('ingestion.proposals'),'knowledge_history.proposals'::regclass::oid
        """).fetchone() == (None, original_oid)
    assert_fact_and_archive(home_dsn, ["adopted", "manual"])
    with psycopg.connect(home_dsn) as conn:
        conn.execute("ALTER TABLE knowledge_history.proposals SET SCHEMA ingestion")
        assert conn.execute("SELECT 'ingestion.proposals'::regclass::oid").fetchone()[0] == original_oid
    with psycopg.connect(make_conninfo(home_dsn, user=READER)) as conn:
        assert conn.execute("SELECT count(*) FROM ingestion.proposals").fetchone() == (2,)
    result = archive()
    assert result.returncode == 0, result.stderr
    result = run_sql(home_dsn, "009_archive_domain_history.sql", domain_database=HOME, domain="home",
                     runtime_role=RUNTIME, backup_role=BACKUP)
    assert result.returncode == 0, result.stderr

    dump = tmp_path / "home.dump"
    subprocess.run(["pg_dump", "--dbname", make_conninfo(home_dsn, user=BACKUP), "--format=custom", "--file", dump],
                   check=True, capture_output=True, text=True, timeout=30)
    subprocess.run(["pg_restore", "--dbname", restore_dsn, "--exit-on-error", dump],
                   check=True, capture_output=True, text=True, timeout=30)
    assert_fact_and_archive(restore_dsn, ["adopted", "manual"])
    migrate(restore_dsn, RESTORED, [], airflow_layout="home")
    with pytest.raises(ValueError, match="different Knowledge layout"):
        migrate(restore_dsn, RESTORED, [], airflow_layout="personal")
    with psycopg.connect(restore_dsn) as conn:
        conn.execute("UPDATE documents.sources SET state='revoked' WHERE id=%s", (UUID(int=5),))
    assert_fact_and_archive(restore_dsn, ["manual"])
    with psycopg.connect(restore_dsn) as conn, pytest.raises(psycopg.errors.ForeignKeyViolation):
        conn.execute("UPDATE core.facts SET proposal_id=%s WHERE predicate='adopted'", (UUID(int=999),))


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("PDKP_CUTOVER_FIXTURE") != "yes", reason="Disposable PostgreSQL required")
@pytest.mark.parametrize("domain", ["home", "personal"])
def test_domain_retirement_preserves_history_without_legacy_search(domain):
    database = f"cutover_{domain}_history"
    backup_role = f"{BACKUP}_{domain}"
    runtime_role = f"{RUNTIME}_{domain}"
    admin = os.environ["PDKP_CUTOVER_DSN"]
    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute(f"CREATE DATABASE {database} TEMPLATE template0")
        conn.execute(f"CREATE ROLE {backup_role} LOGIN BYPASSRLS")
        conn.execute(f"CREATE ROLE {runtime_role} LOGIN")
    dsn = make_conninfo(admin, dbname=database)
    migrations = "db/migrations" if domain == "home" else "db/generic"
    migrate(dsn, database, sorted((ROOT / migrations).glob("*.sql")) + sorted((ROOT / "db/index").glob("*.sql")))
    with psycopg.connect(dsn) as conn:
        owner = conn.execute("SELECT current_user").fetchone()[0]
        conn.execute("""
            INSERT INTO documents.sources(id,paperless_id,paperless_version_id,title,content_fingerprint,
                metadata_revision,activation_run_id,requested_pif_run_id,requested_pif_created)
            VALUES (%s,35,35,'Old fixture',%s,%s,'activation','dispatch',4.5),
                   (%s,36,36,'Current fixture',%s,%s,NULL,NULL,NULL)
        """, (UUID(int=35), FINGERPRINT, METADATA, UUID(int=36), FINGERPRINT, METADATA))
        conn.execute("""
            INSERT INTO documents.chunks(id,source_id,chunk_no,page_no,content)
            VALUES (%s,%s,0,1,'legacy page')
        """, (UUID(int=37), UUID(int=35)))
        conn.execute("INSERT INTO search.embedding_models(key,provider,dimension) VALUES ('fixture','ollama',1024)")
        conn.execute("""
            INSERT INTO search.chunk_embeddings(chunk_id,model_key,embedding)
            VALUES (%s,'fixture',array_fill(1::real, ARRAY[1024])::public.vector)
        """, (UUID(int=37),))
        conn.execute("INSERT INTO public.pif_receipts VALUES ('scope',5.25,'source-scan:receipt')")
        conn.execute("""
            INSERT INTO ingestion.ai_runs(pif_run_id,paperless_id,source_fingerprint,metadata_revision,
                model_revision,processor_release,state) VALUES ('observed',35,%s,%s,'fixture','fixture','validated')
        """, (FINGERPRINT, METADATA))
        conn.execute("""
            INSERT INTO ingestion.index_publications(batch_id,delivery_key,candidate_load_id,scan_id,
                source_id,paperless_version_id,content_fingerprint,metadata_revision,route_revision,
                model_key,processing_profile,chunk_count,record_count)
            VALUES (%s,repeat('c',64),'fixture',%s,%s,36,%s,%s,1,'fixture','fixture',1,0)
        """, (UUID(int=38), UUID(int=39), UUID(int=36), FINGERPRINT, METADATA))
        conn.execute("""
            INSERT INTO ingestion.index_chunks(batch_id,chunk_id,chunk_no,physical_page,content,
                content_sha256,page_revision,embedding)
            VALUES (%s,%s,0,1,'Airflow page',repeat('c',64),repeat('d',64),array_fill(1::real, ARRAY[1024])::public.vector)
        """, (UUID(int=38), UUID(int=40)))
        conn.execute("UPDATE documents.sources SET state='active',index_batch_id=%s WHERE id=%s",
                     (UUID(int=38), UUID(int=36)))
        if domain == "home":
            conn.execute("""
                INSERT INTO core.documented_entities(pif_project,pif_pipeline,pif_target,record_type,entity_id,source_id,
                    source_revision,source_hash,paperless_document_id,physical_page,evidence_quote,evidence_start,
                    evidence_end,validation_state,documentary_status,extraction_run_id,model_revision,payload)
                VALUES ('fixture','fixture','fixture','home.room.v1',%s,%s,%s,%s,35,1,'legacy page',0,11,
                        'proposed','documented','activation','fixture','{}')
            """, (UUID(int=41), UUID(int=35), FINGERPRINT, METADATA))
            conn.execute("""
                INSERT INTO ingestion.documentary_reviews(id,source_id,record_type,pif_project,pif_pipeline,pif_target,
                    entity_id,source_revision,extraction_run_id,decision,actor)
                VALUES (%s,%s,'home.room.v1','fixture','fixture','fixture',%s,%s,'activation','rejected','fixture')
            """, (UUID(int=42), UUID(int=35), UUID(int=41), FINGERPRINT))
        else:
            conn.execute("""
                INSERT INTO ingestion.documentary_reviews(id,source_id,proposal_id,source_fingerprint,pif_run_id,
                    decision,actor) VALUES (%s,%s,%s,%s,'activation','rejected','fixture')
            """, (UUID(int=42), UUID(int=35), UUID(int=41), FINGERPRINT))
        conn.execute("CREATE VIEW documents.fixture_nested_search AS SELECT id FROM documents.readable_chunks")
    result = run_sql(dsn, "005_backup_capture_grants.sql", backup_database=database, backup_role=backup_role,
                     object_owners=json.dumps([owner]))
    assert result.returncode == 0, result.stderr
    result = run_sql(dsn, "006_knowledge_runtime_grants.sql", domain_database=database, runtime_role=runtime_role)
    assert result.returncode == 0, result.stderr
    if domain == "home":
        result = run_sql(dsn, "008_home_archive_proposals.sql", home_database=database, backup_role=backup_role,
                         runtime_role=runtime_role)
        assert result.returncode == 0, result.stderr

    def archive():
        return run_sql(dsn, "009_archive_domain_history.sql", domain_database=database, domain=domain,
                       backup_role=backup_role, runtime_role=runtime_role)

    result = archive()
    assert result.returncode and "does not preserve every prior review" in result.stderr
    with psycopg.connect(dsn) as conn:
        conn.execute("SET LOCAL TIME ZONE 'America/New_York'")
        conn.execute("""
            INSERT INTO ingestion.documentary_review_history(id,origin_key,source_id,paperless_id,record_type,
                source_fingerprint,decision,actor,created_at,original)
            SELECT r.id,repeat('e',64),r.source_id,35,'fixture',%s,r.decision,r.actor,r.created_at,to_jsonb(r)
            FROM ingestion.documentary_reviews r
        """, (FINGERPRINT,))
    result = archive()
    assert result.returncode and "fixture_nested_search depends" in result.stderr
    with psycopg.connect(dsn) as conn:
        assert conn.execute("SELECT to_regclass('knowledge_history.source_dispatch_history')").fetchone() == (None,)
        conn.execute("DROP VIEW documents.fixture_nested_search")
    for _ in range(2):
        result = archive()
        assert result.returncode == 0, result.stderr
    with pytest.raises(ValueError, match="different Knowledge layout"):
        migrate(dsn, database, [])
    migrate(dsn, database, [], airflow_layout=domain)

    with psycopg.connect(dsn) as conn:
        # Removing the live source from a disposable fixture proves that archived
        # rows no longer inherit the old CASCADE and SET NULL behavior.
        conn.execute("DELETE FROM documents.sources WHERE paperless_id=35")
    with psycopg.connect(make_conninfo(dsn, user=backup_role)) as conn:
        assert conn.execute("SELECT count(*) FROM knowledge_history.chunk_embeddings").fetchone() == (1,)
        assert conn.execute("SELECT content FROM knowledge_history.chunks").fetchone() == ("legacy page",)
        assert conn.execute("SELECT delivery_id FROM knowledge_history.pif_receipts").fetchone() == (
            "source-scan:receipt",
        )
        assert conn.execute("SELECT pif_run_id FROM knowledge_history.ai_runs").fetchone() == ("observed",)
        assert conn.execute("SELECT actor FROM knowledge_history.documentary_reviews").fetchone() == ("fixture",)
        assert conn.execute("SELECT actor FROM ingestion.documentary_review_history").fetchone() == ("fixture",)
        assert conn.execute("""
            SELECT paperless_id,activation_reference,dispatch_reference,dispatch_created
            FROM knowledge_history.source_dispatch_history
        """).fetchone() == (35, "activation", "dispatch", 4.5)
        if domain == "home":
            assert conn.execute("""
                SELECT tableoid::regclass::text FROM knowledge_history.documented_entities
            """).fetchone() == ("knowledge_history.documented_rooms",)
    with psycopg.connect(make_conninfo(dsn, user=runtime_role)) as conn:
        assert conn.execute("SELECT content FROM documents.airflow_chunks").fetchall() == [("Airflow page",)]
        assert conn.execute("SELECT count(*) FROM search.airflow_embeddings").fetchone() == (1,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT actor FROM knowledge_history.documentary_reviews")
