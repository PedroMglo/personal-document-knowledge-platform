import hashlib
import json
import os
import stat
import subprocess
from datetime import timedelta
from pathlib import Path
from uuid import UUID

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge.db import bootstrap_airflow, connection, migrate
from scripts import airflow_archive_control
from scripts.airflow_cutover_report import (
    build_report,
    control_fingerprints,
    main,
    registered,
    retirement_inventory,
    reviewed_production_runs,
    verified_production_publication,
    write_report,
)
from scripts.airflow_production_evidence import DAGS, DRIVE_DAG, INDEX

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "a" * 40
FINGERPRINT = "b" * 64
METADATA = "c" * 64
PROFILE = "paperless-archive-pages-ai-v1"
INTERRUPTED = str(UUID(int=501))


def test_production_compares_the_manager_receipt_and_physical_databases():
    endpoints = {name: {"host": "db.prod.internal", "port": "5432", "dbname": name}
                 for name in ("control", "home", "personal")}
    resources = []
    for domain in INDEX:
        for role, database in (("inventory", domain), ("activate", domain), ("index_control", "control")):
            resource = {"host": "db.prod.internal", "port": 5432, "schema": database}
            resources.append({"kind": "connection", "id": f"pdkp_{domain}_{role}", "project_id": "pdkp",
                              "environment": "production", "commit": RELEASE,
                              "request": {"connection": resource}, "bindings": {"connection": resource}})
    project = {"id": "pdkp", "enabled": True, "environment": "production", "commit": RELEASE,
               "resource_envelopes": resources}
    receipt = {"status": "PASS", "projects": [project], "observed_versions": dict.fromkeys(DAGS, RELEASE),
               "manager_commit": "b" * 40}
    deployment = json.dumps(receipt).encode()
    run = {"dag_run_id": "scheduled__fixture", "run_type": "scheduled"}
    record = {"version": 1, "environment": "production", "release": RELEASE, "manager_commit": receipt["manager_commit"],
              "deployment_receipt_sha256": hashlib.sha256(deployment).hexdigest(),
              "dags": dict.fromkeys(DAGS, {}) | {DRIVE_DAG: run}}
    approved = dict.fromkeys(INDEX, {"paperless_id": 11, "paperless_version_id": 100})
    evidence = json.dumps(record).encode()
    folder_id = "approved-folder"
    drive = {"version": 2, "environment": "production", "release": RELEASE, "status": "PASS", "issues": [],
             "dag_run_id": run["dag_run_id"], "evidence_sha256": hashlib.sha256(evidence).hexdigest(),
             "folder_id_sha256": hashlib.sha256(folder_id.encode()).hexdigest(), "snapshot_sha256": "d" * 64,
             "counts": {"eligible": 2, "verified_current": 2}, "current_receipts_completed_in_run": 1}
    drive_payload = json.dumps(drive).encode()
    input_files = {"evidence": evidence, "deployment": deployment, "approved_sources": approved,
                   "approved_drive_folder_id": folder_id, "drive_audit": drive_payload}
    runs, sources, verified = reviewed_production_runs(RELEASE, endpoints, input_files)
    assert (runs, sources) == (record["dags"], approved)
    assert verified["drive_audit"] == {"sha256": hashlib.sha256(drive_payload).hexdigest(), "snapshot_sha256": "d" * 64,
                                       "dag_run_id": run["dag_run_id"], "current_receipts_completed_in_run": 1}
    with pytest.raises(ValueError, match="belong to this cutover and deployment"):
        reviewed_production_runs(RELEASE, endpoints, input_files | {"deployment": deployment + b"\n"})
    with pytest.raises(ValueError, match="endpoints differ"):
        reviewed_production_runs(RELEASE, endpoints | {"personal": endpoints["home"]}, input_files)
    for changed in ({"version": 1}, {"dag_run_id": "scheduled__older"}, {"evidence_sha256": "0" * 64},
                    {"environment": "development"}, {"folder_id_sha256": "0" * 64},
                    {"status": "INCOMPLETE"}, {"current_receipts_completed_in_run": 0},
                    {"counts": {"eligible": 2, "verified_current": 1}}):
        with pytest.raises(ValueError, match="approved folder and selected production run"):
            reviewed_production_runs(RELEASE, endpoints, input_files | {"drive_audit": json.dumps(drive | changed).encode()})


@pytest.mark.integration
@pytest.mark.skipif(os.environ.get("PDKP_CUTOVER_FIXTURE") != "yes", reason="Disposable PostgreSQL required")
def test_cutover_compares_private_baseline_with_verified_generation(tmp_path, monkeypatch, capsys):
    admin = os.environ["PDKP_CUTOVER_DSN"]
    conninfo = conninfo_to_dict(admin)
    dsns = {}
    for slot in ("control", "home", "personal"):
        name = f"cutover_{slot}"
        with psycopg.connect(admin, autocommit=True) as conn:
            conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
        dsns[slot] = make_conninfo(**(conninfo | {"dbname": name}))
        schema = {"control": "db/control", "home": "db/migrations", "personal": "db/generic"}[slot]
        paths = sorted((ROOT / schema).glob("*.sql"))
        if slot != "control":
            paths.extend(sorted((ROOT / "db/index").glob("*.sql")))
        migrate(dsns[slot], name, paths)
        monkeypatch.setenv(f"PDKP_CUTOVER_{slot.upper()}", dsns[slot])

    with psycopg.connect(dsns["control"]) as conn:
        conn.execute("""
            INSERT INTO public.domains(id,database_name,adapter,route_revision,configuration,enabled)
            VALUES ('home','cutover_home','home',1,'{}',true),('personal','cutover_personal','generic',1,'{}',true)
        """)
        conn.execute("""
            INSERT INTO public.document_routes(domain_id,paperless_id,state,fingerprint,metadata_revision)
            SELECT 'home', paperless_id, 'active', %s, %s FROM generate_series(11,14) AS paperless_id
            UNION ALL SELECT 'personal', 11, 'pending', %s, %s
        """, (FINGERPRINT, METADATA, FINGERPRINT, METADATA))
        conn.execute("""
            INSERT INTO public.pif_dispatches(idempotency_key,snapshot_fingerprint,domain_id,project_id,pipeline_id,
                pif_run_id,prepared_sources,state)
            VALUES ('open',repeat('1',64),'home','fixture','fixture','remote-run-11',
                    jsonb_build_array(jsonb_build_object('paperless_id',11,'source_id',%s::text,
                        'fingerprint',%s::text,'metadata_revision',%s::text,'route_revision',1)),'pending'),
                   ('empty',repeat('2',64),'home','fixture','fixture','remote-empty','[]','failed')
        """, (str(UUID(int=11)), FINGERPRINT, METADATA))
        conn.execute("""
            INSERT INTO public.outbox(idempotency_key,domain_id,paperless_id,payload,state)
            VALUES ('out-13','home',13,jsonb_build_object('content_fingerprint',%s::text,
                'metadata_revision',%s::text,'route_revision',1,'processing_profile',%s::text),'dispatched')
        """, (FINGERPRINT, METADATA, PROFILE))
        conn.execute("INSERT INTO public.sync_runs(status,finished_at,processed) VALUES ('completed',now(),4)")
        conn.execute("INSERT INTO public.sync_runs(id,status) VALUES (%s,'running')", (INTERRUPTED,))
    with psycopg.connect(dsns["home"]) as conn:
        for paperless_id in range(11, 15):
            conn.execute("""
                INSERT INTO documents.sources(id,paperless_id,paperless_version_id,title,content_fingerprint,
                    metadata_revision,indexed_profile,model_key)
                VALUES (%s,%s,%s,'do not include in report',%s,%s,%s,'fixture')
            """, (UUID(int=paperless_id), paperless_id, paperless_id, FINGERPRINT, METADATA, PROFILE))
        conn.execute("INSERT INTO public.pif_receipts VALUES ('scope:unattributed',1.25,'opaque-delivery')")
        conn.execute("""
            INSERT INTO ingestion.ai_runs(pif_run_id,paperless_id,source_fingerprint,metadata_revision,
                model_revision,processor_release,state) VALUES ('orphan',14,%s,%s,'fixture','fixture','pending')
        """, (FINGERPRINT, METADATA))
        conn.execute("""
            CREATE ROLE fixture_archive_reader NOLOGIN;
            GRANT SELECT ON ingestion.proposals TO fixture_archive_reader;
            GRANT SELECT(activation_run_id) ON documents.sources TO fixture_archive_reader;
            CREATE VIEW documents.fixture_nested_search AS SELECT id FROM documents.readable_chunks;
        """)

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"release": RELEASE, "databases": {
        name: f"PDKP_CUTOVER_{name.upper()}" for name in dsns}}))
    baseline_path = tmp_path / "baseline.json"
    monkeypatch.setattr("sys.argv", ["airflow_cutover_report", str(manifest), str(baseline_path)])
    assert main() == 0
    cli = capsys.readouterr()
    assert "remote-run-11" not in cli.out
    assert "fixture_archive_reader" not in cli.out
    assert stat.S_IMODE(baseline_path.stat().st_mode) == 0o600
    before_bytes = baseline_path.read_bytes()
    assert main() == 1
    assert "FileExistsError" in capsys.readouterr().err
    assert baseline_path.read_bytes() == before_bytes
    before = json.loads(before_bytes)
    assert len(before["domains"]["home"]["legacy"]["dispatches_for_review"]) == 2
    assert before["domains"]["home"]["legacy"]["receipt_refs"][0]["delivery_id"] == "opaque-delivery"
    assert b"do not include in report" not in before_bytes
    schema = before["retirement_catalogue"]
    assert set(schema) == {"control", "home", "personal"}
    assert all(schema["control"]["candidates"].values())
    assert schema["home"]["candidates"]["core.documented_entities"]
    assert "core.documented_entities" not in schema["personal"]["candidates"]
    assert {
        ("documents.chunks", "documents.readable_chunks"),
        ("documents.chunks", "documents.fixture_nested_search"),
        ("ingestion.proposals", "facts_proposal_id_fkey on core.facts"),
        ("core.documented_entities", "core.documented_rooms"),
        ("public.pif_receipt_mode_guard()", "pif_receipt_mode_guard on public.pif_receipts"),
    } <= {(row["candidate"], row["identity"]) for row in schema["home"]["dependents"]}
    assert all("airflow_chunks" not in row["identity"] for row in schema["home"]["dependents"])
    assert {row["candidate"] for row in schema["home"]["direct_grants"]
            if (row["grantee"], row["privilege"]) == ("fixture_archive_reader", "SELECT")} == {
        "ingestion.proposals", "documents.sources.activation_run_id",
    }
    with connection(dsns["personal"]) as conn:
        conn.execute("SET TRANSACTION READ ONLY")
        incomplete = retirement_inventory({"home": conn})["home"]
    assert incomplete["candidates"]["core.documented_entities"] is False
    assert incomplete["candidates"]["documents.sources.activation_run_id"] is True
    assert all(result["verified_scan"] is None for result in build_report(RELEASE, dsns, before)["domains"].values())
    with pytest.raises(ValueError, match="does not belong"):
        build_report("b" * 40, dsns, before)

    for slot in ("home", "personal"):
        with psycopg.connect(dsns[slot]) as conn:
            conn.execute("""
                CREATE SCHEMA pdkp_models;
                CREATE TABLE pdkp_models.paperless_current_scan(
                    domain_id text,scan_id uuid,scan_load_id text,route_revision int,
                    processing_profile text,policy_sha256 text,observed_at timestamptz
                );
                CREATE TABLE pdkp_models.paperless_current_routes(
                    domain_id text,scan_id uuid,scan_load_id text,policy_sha256 text,paperless_id bigint,
                    paperless_version_id bigint,status text,route_revision int,processing_profile text,
                    content_fingerprint text,metadata_revision text
                );
            """)
            conn.execute("""
                INSERT INTO pdkp_models.paperless_current_scan
                VALUES (%s,%s,%s,1,%s,'policy','2026-01-01T00:00:00Z')
            """, (slot, UUID(int=60), f"{slot}-load", PROFILE))
    with psycopg.connect(dsns["home"]) as conn:
        conn.execute("INSERT INTO search.embedding_models(key,provider,dimension) VALUES ('fixture','ollama',1024)")
        publications = ((11, METADATA), (13, METADATA), (14, "d" * 64))
        for paperless_id, metadata in publications:
            conn.execute("""
                INSERT INTO ingestion.index_publications(batch_id,delivery_key,candidate_load_id,scan_id,source_id,
                    paperless_version_id,content_fingerprint,metadata_revision,route_revision,model_key,
                    processing_profile,chunk_count,record_count)
                VALUES (%s,%s,'index-load',%s,%s,%s,%s,%s,1,'fixture',%s,1,0)
            """, (UUID(int=100 + paperless_id), f"{paperless_id:064d}", UUID(int=60), UUID(int=paperless_id),
                  paperless_id, FINGERPRINT, metadata, PROFILE))
            conn.execute("""
                UPDATE documents.sources SET state='active',index_batch_id=%s,metadata_revision=%s WHERE paperless_id=%s
            """, (UUID(int=100 + paperless_id), metadata, paperless_id))
            if paperless_id != 13:
                conn.execute("""
                    INSERT INTO ingestion.index_chunks(batch_id,chunk_id,chunk_no,physical_page,content,
                        content_sha256,page_revision,embedding)
                    VALUES (%s,gen_random_uuid(),0,1,'synthetic',repeat('1',64),repeat('2',64),
                            array_fill(1::real, ARRAY[1024])::public.vector)
                """, (UUID(int=100 + paperless_id),))
        for paperless_id, status, metadata in ((11, "ready", METADATA), (12, "revoked", None),
                                                (13, "ready", METADATA), (14, "ready", "d" * 64)):
            conn.execute("""
                INSERT INTO pdkp_models.paperless_current_routes
                VALUES ('home',%s,'home-load','policy',%s,%s,%s,1,%s,%s,%s)
            """, (UUID(int=60), paperless_id, paperless_id, status, PROFILE, FINGERPRINT, metadata))
        conn.execute("UPDATE documents.sources SET state='revoked' WHERE paperless_id=12")
    with psycopg.connect(dsns["control"]) as conn:
        conn.execute("""
            UPDATE public.domains SET last_paperless_scan_load_id=id||'-load',last_paperless_scan_route_revision=1,
                                      last_paperless_scan_at='2026-01-01T00:00:00Z';
            UPDATE public.document_routes SET state='revoked',fingerprint=NULL,metadata_revision=NULL
            WHERE domain_id='home' AND paperless_id=12;
        """)
        for paperless_id, metadata in publications:
            conn.execute("""
                UPDATE public.document_routes SET index_batch_id=%s,metadata_revision=%s
                WHERE domain_id='home' AND paperless_id=%s
            """, (UUID(int=100 + paperless_id), metadata, paperless_id))

    report_path = tmp_path / "comparison.json"
    monkeypatch.setattr("sys.argv", ["airflow_cutover_report", str(manifest), str(report_path),
                                    "--baseline", str(baseline_path)])
    assert main() == 0
    assert "opaque-delivery" not in capsys.readouterr().out
    comparison = json.loads(report_path.read_text())
    assert comparison["control_history_unchanged"]
    assert comparison["control_history"] == before["control_history"]
    assert [row["id"] for row in comparison["running_reconciliations"]] == [INTERRUPTED]
    after = comparison["domains"]
    assert all(after["home"]["legacy_unchanged"].values())
    assert {row["baseline"]["paperless_id"]: row["status"] for row in after["home"]["sources"]} == {
        11: "generation_matches", 12: "revocation_recorded", 13: "publication_incomplete", 14: "revision_requires_review",
    }
    assert [row["status"] for row in after["personal"]["sources"]] == ["missing_observation"]

    batch = str(UUID(int=111))
    approved = {"home": {"paperless_id": 11, "paperless_version_id": 11}}
    approval_binding = {"route_revision": 1}
    with connection(dsns["home"]) as domain, connection(dsns["control"]) as control:
        domain.execute("""
            CREATE SCHEMA pdkp_raw;
            CREATE SCHEMA pdkp_index_raw;
            CREATE TABLE pdkp_raw._dlt_loads(load_id text PRIMARY KEY,status int);
            CREATE TABLE pdkp_index_raw._dlt_loads(load_id text PRIMARY KEY,status int);
            CREATE TABLE pdkp_raw.paperless_scans(scan_id text,domain_id text,route_revision int,
                processing_profile text,observed_at timestamptz,_dlt_load_id text);
            INSERT INTO pdkp_raw._dlt_loads VALUES ('home-load',0);
            INSERT INTO pdkp_index_raw._dlt_loads VALUES ('index-load',0);
        """)
        domain.execute("""
            INSERT INTO pdkp_raw.paperless_scans VALUES (%s,'home',1,%s,'2026-01-01T00:00:00Z','home-load')
        """, (str(UUID(int=60)), PROFILE))
        when = domain.execute("SELECT published_at FROM ingestion.index_publications WHERE batch_id=%s",
                              (batch,)).fetchone()["published_at"]
        index = {"run_type": "asset_triggered", "dag_run_id": "selected-run", "route_event_id": 21,
                 "start_date": (when - timedelta(seconds=20)).isoformat(),
                 "end_date": (when + timedelta(seconds=20)).isoformat(), "route_load_ids": ["home-load"],
                 "index_publications": [{"batch_id": batch, "candidate_load_id": "index-load", "asset_event_id": 45}]}
        routes, canonical = registered(control, domain, "home")

        def verify(run, docs):
            return verified_production_publication(domain, "home", approval_binding, routes, canonical,
                                                   {INDEX["home"]: run}, docs)

        publication = verify(index, approved)
        assert (publication["batch_id"], publication["scan_load_id"], publication["publication_event_id"]) == (
            batch, "home-load", 45,
        )
        with pytest.raises(ValueError, match="approved Paperless revision"):
            verify(index, {"home": approved["home"] | {"paperless_version_id": 99}})
        with pytest.raises(ValueError, match="no unique event"):
            verify(index | {"index_publications": []}, approved)
        with pytest.raises(ValueError, match="committed loads and interval"):
            verify(index | {"route_load_ids": ["different-run"]}, approved)
        domain.execute("UPDATE pdkp_index_raw._dlt_loads SET status=1 WHERE load_id='index-load'")
        with pytest.raises(ValueError, match="committed loads and interval"):
            verify(index, approved)

    with psycopg.connect(dsns["home"]) as conn:
        conn.execute("UPDATE public.pif_receipts SET delivery_id='changed-after-baseline'")
    assert build_report(RELEASE, dsns, before)["domains"]["home"]["legacy_unchanged"]["receipts"] is False

    with psycopg.connect(dsns["control"]) as conn:
        conn.execute("""
            CREATE ROLE cutover_limited LOGIN;
            GRANT SELECT ON public.domains TO cutover_limited;
            ALTER TABLE public.domains ENABLE ROW LEVEL SECURITY;
            CREATE POLICY cutover_home_only ON public.domains FOR SELECT TO cutover_limited USING (id = 'home');
        """)
    limited_control = make_conninfo(dsns["control"], user="cutover_limited")
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match="row-level security"):
        build_report(RELEASE, dsns | {"control": limited_control}, before)

    backup_role, runtime_role = "fixture_catalogue_backup", "fixture_catalogue_api"
    with psycopg.connect(dsns["control"]) as conn:
        conn.execute(f"CREATE ROLE {backup_role} LOGIN BYPASSRLS")
        conn.execute(f"CREATE ROLE {runtime_role} LOGIN")
        conn.execute(f"GRANT SELECT, MAINTAIN ON public.pif_dispatches,public.sync_runs,public.outbox TO {backup_role}")
        conn.execute(f"GRANT SELECT ON public.domains,public.document_routes TO {runtime_role}")
        conn.execute("INSERT INTO public.webhook_hints(paperless_id) VALUES (14)")
        conn.execute("CREATE VIEW public.fixture_dispatch_reader AS SELECT idempotency_key FROM public.outbox")
    manifest = {"release": RELEASE, "backup_role": backup_role, "runtime_role": runtime_role,
                "maintenance": {"environment": "dev"}, "comparison_sha256": hashlib.sha256(
                    report_path.read_bytes()
                ).hexdigest()}
    window = {"project_id": "pdkp", "window_id": "fixture"}
    monkeypatch.setattr(airflow_archive_control, "check_airflow_maintenance", lambda *_: window)
    with pytest.raises(ValueError, match="does not cover"):
        airflow_archive_control.archive_catalogue(manifest, report_path.read_bytes(), dsns["control"])

    with psycopg.connect(dsns["home"]) as conn:
        conn.execute("UPDATE public.pif_receipts SET delivery_id='opaque-delivery'")
        conn.execute("""
            INSERT INTO ingestion.index_chunks(batch_id,chunk_id,chunk_no,physical_page,content,
                content_sha256,page_revision,embedding)
            VALUES (%s,gen_random_uuid(),0,1,'synthetic',repeat('1',64),repeat('2',64),
                    array_fill(1::real, ARRAY[1024])::public.vector)
        """, (UUID(int=113),))
    with psycopg.connect(dsns["personal"]) as conn:
        conn.execute("""
            INSERT INTO pdkp_models.paperless_current_routes(domain_id,scan_id,scan_load_id,policy_sha256,paperless_id,
                status,route_revision,processing_profile)
            VALUES ('personal',%s,'personal-load','policy',11,'revoked',1,%s)
        """, (UUID(int=60), PROFILE))
    with psycopg.connect(dsns["control"]) as conn:
        conn.execute("""
            UPDATE public.document_routes SET state='revoked',fingerprint=NULL,metadata_revision=NULL
            WHERE domain_id='personal' AND paperless_id=11
        """)
    reviewed = tmp_path / "reviewed_comparison.json"
    write_report(reviewed, build_report(RELEASE, dsns, before))
    payload = reviewed.read_bytes()
    manifest["comparison_sha256"] = hashlib.sha256(payload).hexdigest()

    with pytest.raises(ValueError, match="Production retirement requires verified publications"):
        airflow_archive_control.archive_catalogue(manifest | {"maintenance": {"environment": "prd"}},
                                                payload, dsns["control"])
    no_drive = json.loads(payload)
    no_drive["production_evidence"] = {"sha256": "1" * 64, "deployment_receipt_sha256": "2" * 64}
    for domain in no_drive["domains"].values():
        domain["production_publication"] = {"dag_run_id": "proven-domain-fixture"}
    unapproved = json.dumps(no_drive).encode()
    prd_manifest = manifest | {"maintenance": {"environment": "prd"},
                               "comparison_sha256": hashlib.sha256(unapproved).hexdigest()}
    with pytest.raises(ValueError, match="Production retirement requires verified archive coverage"):
        airflow_archive_control.compare_receipt(unapproved, prd_manifest, dsns["control"])
    with pytest.raises(ValueError, match="interruption decision for every running reconciliation"):
        airflow_archive_control.archive_catalogue(manifest, payload, dsns["control"])
    interruptions = {INTERRUPTED: "The synthetic original worker was stopped before the reviewed window."}
    manifest["reviewed_interrupted_reconciliations"] = interruptions

    def archive():
        return airflow_archive_control.archive_catalogue(manifest, payload, dsns["control"])

    with psycopg.connect(dsns["control"]) as conn:
        conn.execute("UPDATE public.outbox SET payload=payload||'{\"extra\":true}'")
    with pytest.raises(ValueError, match="history changed"):
        archive()
    with psycopg.connect(dsns["control"]) as conn:
        conn.execute("UPDATE public.outbox SET payload=payload-'extra'")
    with pytest.raises(ValueError, match="permissions, dependencies or maintenance changed"):
        archive()
    with psycopg.connect(dsns["control"]) as conn:
        assert conn.execute("SELECT to_regnamespace('knowledge_history')").fetchone() == (None,)
        conn.execute("DROP VIEW public.fixture_dispatch_reader")
    checks = iter((window, {"project_id": "pdkp", "window_id": "different"}))
    monkeypatch.setattr(airflow_archive_control, "check_airflow_maintenance", lambda *_: next(checks))
    with pytest.raises(ValueError, match="permissions, dependencies or maintenance changed"):
        archive()
    monkeypatch.setattr(airflow_archive_control, "check_airflow_maintenance", lambda *_: window)
    first = archive()
    assert first["status"] == "CATALOGUE_ARCHIVED"
    assert first["reviewed_interrupted_reconciliations"] == 1
    assert archive() == first
    with psycopg.connect(dsns["control"]) as conn:
        assert conn.execute("SELECT to_regclass('public.pif_dispatches'),to_regclass('public.outbox')").fetchone() == (
            None, None,
        )
        assert conn.execute("SELECT paperless_id,processed_at FROM public.webhook_hints").fetchone() == (14, None)
        assert conn.execute("""
            SELECT name FROM public.knowledge_migrations WHERE name LIKE 'airflow_layout/%'
        """).fetchall() == [("airflow_layout/control/retired",)]
        assert not conn.execute("SELECT 1 FROM public.knowledge_migrations WHERE name LIKE 'db/native/%'").fetchall()
    with pytest.raises(ValueError, match="different Knowledge layout"):
        migrate(dsns["control"], "cutover_control", [])
    with pytest.raises(ValueError, match="different Knowledge layout"):
        bootstrap_airflow(dsns["control"], "cutover_control", "control")
    forward = tmp_path / "use_airflow_layout.sql"
    forward.write_text("CREATE TABLE public.fixture_airflow_migration(id bigint PRIMARY KEY);\n")
    for _ in range(2):
        migrate(dsns["control"], "cutover_control", [forward], namespace="fixture", airflow_layout="control")
    backup_dsn = make_conninfo(dsns["control"], user=backup_role)
    with psycopg.connect(backup_dsn) as conn:
        conn.execute("LOCK TABLE knowledge_history.pif_dispatches,knowledge_history.outbox IN SHARE MODE NOWAIT")
        assert conn.execute("SELECT count(*) FROM knowledge_history.pif_dispatches").fetchone() == (2,)
        assert conn.execute("SELECT state FROM knowledge_history.outbox").fetchone() == ("dispatched",)
        assert conn.execute("SELECT status,processed FROM knowledge_history.sync_runs ORDER BY status").fetchall() == [
            ("completed", 4), ("running", 0),
        ]
    with psycopg.connect(make_conninfo(dsns["control"], user=runtime_role)) as conn:
        assert conn.execute("SELECT count(*) FROM public.document_routes").fetchone() == (5,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute("SELECT pif_run_id FROM knowledge_history.pif_dispatches")

    with psycopg.connect(admin, autocommit=True) as conn:
        conn.execute("CREATE DATABASE cutover_catalogue_restored TEMPLATE template0")
    restored_dsn = make_conninfo(admin, dbname="cutover_catalogue_restored")
    dump = tmp_path / "catalogue_history.dump"
    subprocess.run(["pg_dump", "--dbname", backup_dsn, "--schema", "knowledge_history", "--format=custom",
                    "--file", dump], check=True, capture_output=True, timeout=30)
    subprocess.run(["pg_restore", "--dbname", restored_dsn, "--exit-on-error", dump],
                   check=True, capture_output=True, timeout=30)
    with connection(restored_dsn) as conn:
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        assert control_fingerprints(conn, "knowledge_history") == first["inventory"]
        row = conn.execute("""
            SELECT comparison_sha256,reviewed_interrupted_reconciliations FROM knowledge_history.catalogue_retirement
        """).fetchone()
        assert row == {"comparison_sha256": first["comparison_sha256"], "reviewed_interrupted_reconciliations": interruptions}
