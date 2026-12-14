"""Fit two scoped index writers to an isolated TLS PostgreSQL/dbt fixture."""

import hashlib
import os
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import UUID, uuid4

import psycopg2
from dlt.pipeline.pipeline import Pipeline
from pdkp_ai.model_policy import CHAT_MODEL, EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS, input_digest
from pdkp_ai.private_gateway import GPUReceipt, embedding_request, extraction_request
from pdkp_knowledge.archive_reviews import archive_documentary_reviews
from pdkp_knowledge.build_routes import build
from pdkp_knowledge.index_activation import activate_index, connect, revoke_index
from pdkp_knowledge.index_selection import IndexSelection, IndexTarget, select_work
from pdkp_knowledge.index_workflow import apply_target, prepare
from pdkp_knowledge.paperless_pages import ObservationChanged
from pdkp_knowledge.scan_receipt import record_scan
from pipelines.paperless_index import committed_receipt, stage_document
from pipelines.paperless_inventory import load_paperless_inventory, load_registered_inventory
from psycopg2 import sql
from psycopg2.extras import Json
from sources.pdkp_paperless_inventory import PaperlessReader, source_scope
from test_paperless_inventory_postgres import PaperlessFixture

TEXT = "A ficha documenta a bomba Boreal com caudal de 25 litros."
QUOTE = "bomba Boreal com caudal de 25 litros"


class FixturePaperless(PaperlessFixture):
    @staticmethod
    def document(identifier, tags):
        return {**PaperlessFixture.document(identifier, tags), "document_type": 1, "page_count": 1, "content": TEXT}

    def get(self, reader, path, *, params=None, document_detail=False):
        if params == {"fields": "id,tags,owner,document_type"}:
            row = self.details.get(int(path.split("/")[3]))
            return {key: row[key] for key in params["fields"].split(",")} if row else None
        return super().get(reader, path, params=params, document_detail=document_detail)


class FixtureGPU:
    def verify_models(self, *, generation):
        assert generation is True

    def extract(self, *, instructions, text, physical_page, schema):
        assert text == TEXT and physical_page == 1
        evidence = {"page": physical_page, "quote": QUOTE}
        output = {"entities": [{
            "kind": "equipment", "label": "bomba Boreal", "room": None, "manufacturer": None, "model": "Boreal",
            "reference": None, "value": "25", "unit": "litros", "status": "documented", "evidence": evidence,
        }]} if "entities" in schema["properties"] else {"claims": [{
            "subject": "bomba Boreal", "predicate": "caudal", "value": "25 litros", "documentary_status": "documented",
            "evidence": evidence,
        }]}
        request = extraction_request(instructions=instructions, text=text, physical_page=physical_page, schema=schema)
        return output, GPUReceipt(CHAT_MODEL, MODELS[CHAT_MODEL], input_digest(request), 4096)

    def embed(self, texts):
        assert texts == [TEXT]
        vector = (1.0, *([0.0] * (EMBEDDING_DIMENSIONS - 1)))
        return (vector,), GPUReceipt(EMBEDDING_MODEL, MODELS[EMBEDDING_MODEL], input_digest(embedding_request(texts)), 4096)


@unittest.skipUnless("PDKP_INDEX_DBT_BINARY" in os.environ, "requires disposable TLS PostgreSQL and native dbt")
class PaperlessIndexPostgresTest(unittest.TestCase):
    def setUp(self):
        self.common = {"host": "127.0.0.1", "port": int(os.environ["PDKP_PAPERLESS_FIXTURE_PORT"]),
                       "username": "pdkp_fixture", "password": os.environ["PDKP_PAPERLESS_FIXTURE_PASSWORD"],
                       "query": {"sslmode": "verify-full", "sslrootcert": os.environ["PDKP_INDEX_PG_CERT"]}}
        self.scratch = Path(self.enterContext(TemporaryDirectory()))
        self.fixture = FixturePaperless()
        self.enterContext(patch.object(PaperlessReader, "get", autospec=True, side_effect=self.fixture.get))
        self.gpu = self.enterContext(patch("pipelines.paperless_index.PrivateGPU", return_value=FixtureGPU()))

    def sql(self, database, statement, params=None):
        with closing(psycopg2.connect(
            host=self.common["host"], port=self.common["port"], dbname=database, user=self.common["username"],
            password=self.common["password"], **self.common["query"],
        )) as conn:
            conn.autocommit = True
            with conn.cursor() as cursor:
                cursor.execute(statement, params)
                return cursor.fetchall() if cursor.description else None

    def domain(self, domain, suffix=""):
        restricted = domain == "personal"
        database = f"pdkp_index_fixture_{domain}{suffix}"
        writer = f"pdkp_index_writer_{domain}{suffix}"
        self.sql("postgres", sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        self.sql("postgres", sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(writer)),
                 (self.common["password"],))
        self.sql(database, sql.SQL("CREATE SCHEMA pdkp_index_raw AUTHORIZATION {}").format(sql.Identifier(writer)))
        self.sql(database, "CREATE SCHEMA pdkp_models")
        self.sql(database, sql.SQL("GRANT USAGE ON SCHEMA pdkp_models TO {}").format(sql.Identifier(writer)))
        self.sql(database, sql.SQL("ALTER DEFAULT PRIVILEGES IN SCHEMA pdkp_models GRANT SELECT ON TABLES TO {}")
                 .format(sql.Identifier(writer)))
        policy = {"domain_id": domain, "database": database, "route_revision": 1, "allow_restricted": restricted,
                  "sensitivity": "restricted" if restricted else "technical",
                  "processing_profile": "paperless-single-page-ai-v1",
                  "route": {"require_all_tags": ["Sensivel/Restrito"] if restricted else ["Casa"],
                            "deny_any_tags": ["Rever/Indexacao"], "approved_owner_ids": [7],
                            "approval_tag": "Pessoal/Aprovado" if restricted else "Indexacao/Aprovada",
                            "document_type_ids": [1]}}
        state = self.scratch / domain
        state.mkdir()
        return policy, {**self.common, "database": database}, writer, state

    def observe(self, policy, database, state):
        return load_paperless_inventory(policy=policy, credentials=database,
                                        paperless={"base": "http://paperless.example.invalid", "token": "synthetic"},
                                        state_dir=str(state)).loads_ids

    def verify(self, policy, database, loads, receipts=None):
        return build(binary=os.environ["PDKP_INDEX_DBT_BINARY"],
                     project_dir=str(Path(__file__).resolve().parents[2] / "dbt"),
                     artifacts_dir=str(self.scratch), attempt=1, database=database, policy=policy,
                     load_ids=loads, index_receipts=receipts)

    def stage(self, policy, database, writer, state, loads, identifier, source_uuid, reindex_nonce=None):
        return stage_document(
            policy=policy, database={**database, "username": writer}, state_dir=str(state),
            paperless={"base": "http://paperless.example.invalid", "token": "synthetic"},
            pdf_python=sys.executable, page_policy={}, gpu_socket="/run/fixture/gpu.sock", gpu_relay_uid=1000,
            load_ids=loads, paperless_id=identifier, source_uuid=source_uuid, reindex_nonce=reindex_nonce,
        )

    def test_first_scan_rechecks_sources_and_routes_that_predate_the_checkpoint(self):
        migrations = Path(os.environ["PDKP_INDEX_FIXTURE_MIGRATIONS"])
        policy, database, _, state = self.domain("home", "_cutover")
        control = "pdkp_control_cutover_fixture"
        self.sql("postgres", sql.SQL("CREATE DATABASE {}").format(sql.Identifier(control)))
        for path in sorted((migrations / "control").glob("*.sql")):
            self.sql(control, path.read_text())
        for folder in ("migrations", "index"):
            for path in sorted((migrations / folder).glob("*.sql")):
                self.sql(database["database"], path.read_text())
        config = {**policy, "id": "home", "embedding": {
            "provider": "ollama", "model": EMBEDDING_MODEL, "revision": MODELS[EMBEDDING_MODEL],
            "dimension": EMBEDDING_DIMENSIONS,
        }}
        config.pop("domain_id")
        self.sql(control, """
            INSERT INTO domains(id,database_name,adapter,route_revision,configuration,enabled)
            VALUES ('home',%s,'home',1,%s,true),('personal','fixture_unrelated','generic',1,'{}',true);
            INSERT INTO document_routes(domain_id,paperless_id,state)
            VALUES ('home',41,'active'),('home',51,'pending'),('personal',61,'active');
        """, (database["database"], Json(config)))
        canonical = str(uuid4())
        self.sql(database["database"], """
            INSERT INTO documents.sources(id,paperless_id,title,state)
            VALUES (%s,31,'Previously indexed', 'active'),(gen_random_uuid(),41,'Previously indexed','active')
        """, (canonical,))
        self.fixture.details[31] = self.fixture.document(31, [1, 2])
        self.fixture.archives[31] = True
        access = dict(policy=policy, paperless={"base": "http://paperless.example.invalid", "token": "synthetic"},
                      control_database={**self.common, "database": control}, control_database_name=control)

        def inventory():
            return load_registered_inventory(**access, credentials=database, state_dir=str(state)).loads_ids

        first = inventory()
        self.assertTrue(self.verify(policy, database, first)["validated"])
        loads = inventory()
        self.assertTrue(self.verify(policy, database, loads)["validated"])
        self.assertEqual(self.sql(database["database"], """
            SELECT visible_approved,changes FROM pdkp_raw.paperless_scans ORDER BY observed_at
        """), [(2, 4), (2, 0)])
        self.assertFalse(any(path.startswith("/api/documents/61/") for _, path, _ in self.fixture.calls))
        options = dict(policy=policy, database=database, control_database=access["control_database"],
                       control_database_name=control, load_ids=loads)
        selected = select_work(**options, page_policy={})
        self.assertEqual(selected.revocations, (41, 51))
        self.assertIn(IndexTarget(31, UUID(canonical), None), selected.candidates)

        self.fixture.details[41] = self.fixture.document(41, [1, 2])
        self.fixture.archives[41] = True
        with self.assertRaises(ObservationChanged):
            revoke_index(**options, paperless=access["paperless"], paperless_id=41)
        del self.fixture.details[41]
        for identifier in selected.revocations:
            self.assertEqual(revoke_index(**options, paperless=access["paperless"], paperless_id=identifier), {
                "revoked": True,
            })
        self.assertEqual(self.sql(control, "SELECT paperless_id,state FROM document_routes ORDER BY paperless_id"), [
            (41, "revoked"), (51, "revoked"), (61, "active"),
        ])
        self.assertEqual(self.sql(database["database"], """
            SELECT id::text,state FROM documents.sources WHERE paperless_id=31
        """), [(canonical, "active")])

    def test_native_delivery_provenance_retry_scope_and_revocation(self):
        staged = {}
        for domain, identifier in (("home", 1), ("personal", 2)):
            policy, database, writer, state = self.domain(domain)
            loads = self.observe(policy, database, state)
            self.assertTrue(self.verify(policy, database, loads)["validated"])
            source_uuid = str(uuid4())
            receipt = self.stage(policy, database, writer, state, loads, identifier, source_uuid)
            self.assertFalse(receipt["existing"])
            self.assertTrue(self.verify(policy, database, loads, [receipt])["validated"])
            self.assertEqual(self.sql(policy["database"], """
                SELECT domain_id, payload->>'chunk_count', payload->>'record_count', payload->>'source_uuid'
                FROM pdkp_models.paperless_index_deliveries
            """), [(domain, "1", "1", source_uuid)])
            self.assertEqual(self.sql(policy["database"], """
                SELECT physical_page, jsonb_array_length(embedding), content FROM pdkp_models.paperless_index_chunks
            """), [(1, EMBEDDING_DIMENSIONS, TEXT)])
            kind = "home.equipment.v1" if domain == "home" else "document.fact.v1"
            self.assertEqual(self.sql(policy["database"], """
                SELECT domain_id, record_type, source_uuid FROM pdkp_models.paperless_index_documentary_records
            """), [(domain, kind, source_uuid)])
            staged[domain] = (policy, database, writer, state, loads, identifier, source_uuid, receipt)

        policy, database, writer, state, first_loads, identifier, source_uuid, first_receipt = staged["home"]
        dbname = policy["database"]
        repeated_loads = self.observe(policy, database, state)
        self.assertNotEqual(first_loads, repeated_loads)
        self.verify(policy, database, repeated_loads)
        recovery_state = self.scratch / "recreated_worker_state"
        recovery_state.mkdir()
        existing = self.stage(policy, database, writer, recovery_state, repeated_loads, identifier, source_uuid)
        self.assertEqual(existing, {**first_receipt, "existing": True})
        self.assertTrue(self.verify(policy, database, repeated_loads, [existing])["validated"])
        self.assertEqual(self.gpu.call_count, 2)
        with self.assertRaises(ObservationChanged):
            self.stage(policy, database, writer, state, first_loads, identifier, source_uuid)

        self.sql(dbname, "UPDATE pdkp_index_raw._dlt_loads SET status = 1 WHERE load_id = %s",
                 (first_receipt["load_id"],))
        self.assertEqual(self.sql(dbname, "SELECT delivery_key FROM pdkp_models.paperless_index_deliveries"), [])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM pdkp_models.paperless_index_chunks"), [(0,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM pdkp_models.paperless_index_documentary_records"), [(0,)])
        self.sql(dbname, "UPDATE pdkp_index_raw._dlt_loads SET status = 0 WHERE load_id = %s",
                 (first_receipt["load_id"],))
        self.sql(dbname, """
            UPDATE pdkp_index_raw.paperless_index_candidates
            SET payload = jsonb_set(payload, '{documentary,evidence_quote}', '"Invented quote"')
            WHERE kind = 'record'
        """)
        self.assertEqual(self.sql(dbname, "SELECT delivery_key FROM pdkp_models.paperless_index_deliveries"), [])
        with self.assertRaises(subprocess.CalledProcessError):
            self.verify(policy, database, repeated_loads, [first_receipt])

        original = self.fixture.details.pop(identifier)
        self.fixture.visible.remove(identifier)
        revoked = self.observe(policy, database, state)
        self.verify(policy, database, revoked)
        with self.assertRaises(ObservationChanged):
            self.stage(policy, database, writer, state, revoked, identifier, source_uuid)
        self.assertEqual(self.sql(dbname, "SELECT delivery_key FROM pdkp_models.paperless_index_deliveries"), [])

        self.fixture.details[identifier] = original
        self.fixture.visible.append(identifier)
        restored = self.observe(policy, database, state)
        self.verify(policy, database, restored)

        def lose_reply_after_commit(conn, key):
            if committed_receipt(conn, key):
                raise ConnectionError("Simulated lost reply after commit")

        with patch("pipelines.paperless_index.committed_receipt", side_effect=lose_reply_after_commit):
            with self.assertRaisesRegex(ConnectionError, "lost reply"):
                self.stage(policy, database, writer, state, restored, identifier, source_uuid)
        recovered = self.stage(policy, database, writer, state, restored, identifier, source_uuid)
        self.assertTrue(recovered["existing"])
        self.assertNotEqual(recovered["delivery_key"], first_receipt["delivery_key"])
        self.assertEqual(self.gpu.call_count, 3)
        self.assertTrue(self.verify(policy, database, restored, [recovered])["validated"])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM pdkp_index_raw.paperless_index_candidates"), [(6,)])
        self.assertEqual(self.sql(dbname, "SELECT delivery_key FROM pdkp_models.paperless_index_deliveries"),
                         [(recovered["delivery_key"],)])
        with closing(psycopg2.connect(
            host=self.common["host"], port=self.common["port"], dbname=staged["personal"][0]["database"],
            user=writer, password=self.common["password"], **self.common["query"],
        )) as conn, conn.cursor() as cursor, self.assertRaises(psycopg2.errors.InsufficientPrivilege):
            cursor.execute("SELECT delivery_key FROM pdkp_models.paperless_index_deliveries")

        nonce = str(uuid4())
        with patch.object(Pipeline, "load", side_effect=RuntimeError("Simulated interruption before load")):
            with self.assertRaisesRegex(RuntimeError, "interruption before load"):
                self.stage(policy, database, writer, state, restored, identifier, source_uuid, nonce)
        self.assertEqual(self.gpu.call_count, 4)
        resumed = self.stage(policy, database, writer, state, restored, identifier, source_uuid, nonce)
        self.assertTrue(resumed["existing"])
        self.assertEqual(self.gpu.call_count, 4)
        self.assertNotEqual(resumed["delivery_key"], recovered["delivery_key"])
        self.assertTrue(self.verify(policy, database, restored, [resumed])["validated"])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM pdkp_index_raw.paperless_index_candidates"), [(9,)])

    def test_webhook_acknowledgement_waits_for_current_scans_from_both_domains(self):
        migrations = Path(os.environ["PDKP_INDEX_FIXTURE_MIGRATIONS"])
        control = "pdkp_control_webhook_fixture"
        self.sql("postgres", sql.SQL("CREATE DATABASE {}").format(sql.Identifier(control)))
        for path in sorted((migrations / "control").glob("*.sql")):
            self.sql(control, path.read_text())

        domains = {}
        for name, folder in (("home", "migrations"), ("personal", "generic")):
            policy, database, _, state = self.domain(name, "_hooks")
            for path in sorted((migrations / folder).glob("*.sql")):
                self.sql(database["database"], path.read_text())
            config = {**policy, "id": name, "embedding": {
                "provider": "ollama", "model": EMBEDDING_MODEL, "revision": MODELS[EMBEDDING_MODEL],
                "dimension": EMBEDDING_DIMENSIONS,
            }}
            self.sql(control, """
                INSERT INTO public.domains(id,database_name,adapter,route_revision,configuration,enabled)
                VALUES (%s,%s,%s,1,%s,true)
            """, (name, policy["database"], name, Json(config)))
            role = f"fixture_webhook_{name}"
            self.sql("postgres", sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s").format(sql.Identifier(role)),
                     (self.common["password"],))
            domains[name] = policy, database, state, {**self.common, "database": control, "username": role}

        grants_path = Path(__file__).resolve().parents[2] / "scripts/sql/002_control_catalogue_grants.sql"
        test_env = {**os.environ, "PGPASSWORD": self.common["password"], "PGSSLMODE": "verify-full",
                    "PGSSLROOTCERT": os.environ["PDKP_INDEX_PG_CERT"]}
        subprocess.run(["psql", "-X", "-h", self.common["host"], "-p", str(self.common["port"]),
                        "-U", self.common["username"], "-d", control, "-v", f"catalogue_database={control}",
                        "-v", "home_role=fixture_webhook_home", "-v", "personal_role=fixture_webhook_personal",
                        "-f", grants_path], env=test_env, check=True, capture_output=True, timeout=30)

        def capture(name):
            policy, database, state, scoped = domains[name]
            loads = load_registered_inventory(policy=policy, credentials=database,
                                              paperless={"base": "http://paperless.example.invalid",
                                                         "token": "synthetic"},
                                              state_dir=str(state), control_database=scoped,
                                              control_database_name=control).loads_ids
            self.assertTrue(self.verify(policy, database, loads)["validated"])
            return loads

        def publish(name, loads):
            policy, database, _, scoped = domains[name]
            return record_scan(policy=policy, database=database, control_database_name=control,
                               control_database=scoped, load_ids=loads)

        def hints():
            return dict(self.sql(control, "SELECT paperless_id,processed_at FROM public.webhook_hints"))

        self.sql(control, """
            INSERT INTO public.webhook_hints(paperless_id,processed_at) VALUES (10,'2026-01-01T00:00:00Z');
            INSERT INTO public.webhook_hints(paperless_id) VALUES (11)
        """)
        previous = hints()[10]
        self.fixture.visible = []
        original_observe = PaperlessReader.observe

        def during_observation(reader, *args, **kwargs):
            self.sql(control, "INSERT INTO public.webhook_hints(paperless_id) VALUES (12)")
            return original_observe(reader, *args, **kwargs)

        with patch.object(PaperlessReader, "observe", autospec=True, side_effect=during_observation):
            home = capture("home")
        personal = capture("personal")
        self.assertEqual(hints(), {10: previous, 11: None, 12: None})
        with ThreadPoolExecutor(max_workers=2) as executor:
            home_receipt = executor.submit(publish, "home", home)
            personal_receipt = executor.submit(publish, "personal", personal)
            self.assertEqual(home_receipt.result(), {"recorded": True})
            self.assertEqual(personal_receipt.result(), {"recorded": True})
        after = hints()
        self.assertEqual(after[10], previous)
        self.assertIsNotNone(after[11])
        self.assertIsNone(after[12])
        self.assertEqual(publish("home", home), {"recorded": True})
        self.assertEqual(hints(), after)

        self.sql(control, """
            UPDATE public.domains SET route_revision=2,
                configuration=jsonb_set(configuration,'{route_revision}','2')
            WHERE id='personal'
        """)
        self.assertEqual(publish("home", capture("home")), {"recorded": True})
        self.assertIsNone(hints()[12])
        policy, database, state, scoped = domains["personal"]
        domains["personal"] = {**policy, "route_revision": 2}, database, state, scoped
        self.assertEqual(publish("personal", capture("personal")), {"recorded": True})
        self.assertEqual(hints()[11], after[11])
        self.assertIsNotNone(hints()[12])

        for name, (_, _, _, scoped) in domains.items():
            with closing(connect(scoped, control)) as connection, connection, connection.cursor() as cursor:
                cursor.execute("SELECT id FROM public.domains")
                self.assertEqual(cursor.fetchall(), [{"id": name}])
                with self.assertRaises(psycopg2.errors.InsufficientPrivilege):
                    cursor.execute("SELECT paperless_id FROM public.webhook_hints")

    def test_activation_retry_and_revocation_preserve_documentary_generations(self):
        migrations = Path(os.environ["PDKP_INDEX_FIXTURE_MIGRATIONS"])
        policy, database, writer, state = self.domain("home", "_activation")
        dbname = policy["database"]
        control = "pdkp_control_activation_fixture"
        self.sql("postgres", sql.SQL("CREATE DATABASE {}").format(sql.Identifier(control)))
        for directory in ("control",):
            for path in sorted((migrations / directory).glob("*.sql")):
                self.sql(control, path.read_text())
        for directory in ("migrations", "index"):
            for path in sorted((migrations / directory).glob("*.sql")):
                self.sql(dbname, path.read_text())
        config = {**policy, "id": "home", "embedding": {
            "provider": "ollama", "model": EMBEDDING_MODEL, "revision": MODELS[EMBEDDING_MODEL],
            "dimension": EMBEDDING_DIMENSIONS,
        }}
        config.pop("domain_id")
        self.sql(control, """
            INSERT INTO domains(id,database_name,adapter,route_revision,configuration,enabled)
            VALUES ('home',%s,'home',1,%s,true)
        """, (dbname, Json(config)))
        self.sql("postgres", "CREATE ROLE fixture_control_activator LOGIN PASSWORD %s", (self.common["password"],))
        self.sql(control, """
            GRANT SELECT ON domains TO fixture_control_activator;
            GRANT UPDATE (last_paperless_scan_at, last_paperless_scan_load_id, last_paperless_scan_route_revision,
                           last_paperless_webhook_cutoff)
                ON domains TO fixture_control_activator;
            GRANT SELECT, INSERT, UPDATE ON document_routes TO fixture_control_activator;
            GRANT INSERT ON audit_events TO fixture_control_activator;
            GRANT USAGE ON SEQUENCE audit_events_id_seq TO fixture_control_activator;
        """)
        self.sql("postgres", "CREATE ROLE fixture_domain_activator LOGIN PASSWORD %s", (self.common["password"],))
        self.sql(dbname, """
            GRANT USAGE ON SCHEMA pdkp_models,documents,search,ingestion TO fixture_domain_activator;
            ALTER DEFAULT PRIVILEGES IN SCHEMA pdkp_models GRANT SELECT ON TABLES TO fixture_domain_activator;
            GRANT SELECT, INSERT, UPDATE ON documents.sources TO fixture_domain_activator;
            GRANT SELECT, INSERT ON search.embedding_models,ingestion.index_publications,
                ingestion.index_chunks,ingestion.index_documentary_records,
                ingestion.index_documentary_reviews TO fixture_domain_activator;
            GRANT SELECT ON ingestion.documentary_review_history TO fixture_domain_activator;
            GRANT EXECUTE ON FUNCTION ingestion.carry_documentary_reviews(uuid) TO fixture_domain_activator;
        """)
        scoped_options = dict(policy=policy, database={**database, "username": "fixture_domain_activator"},
                              control_database={**self.common, "database": control,
                                                "username": "fixture_control_activator"},
                              control_database_name=control)

        def plan(scan):
            return select_work(**scoped_options, load_ids=scan, page_policy={})

        self.fixture.visible = []
        empty = self.observe(policy, database, state)
        self.verify(policy, database, empty)
        self.assertEqual(record_scan(**scoped_options, load_ids=empty), {"recorded": True})
        self.assertEqual(plan(empty), IndexSelection((), ()))
        self.fixture.visible = [1, 2]
        loads = self.observe(policy, database, state)
        self.verify(policy, database, loads)
        self.assertEqual(record_scan(**scoped_options, load_ids=loads), {"recorded": True})
        self.assertEqual(record_scan(**scoped_options, load_ids=loads), {"recorded": True})
        recorded, = self.sql(control, "SELECT last_paperless_scan_load_id FROM domains WHERE id='home'")[0]
        self.assertIn(recorded, loads)
        with self.assertRaises(ObservationChanged):
            record_scan(**scoped_options, load_ids=empty)
        with self.assertRaises(ObservationChanged):
            plan(empty)
        new = plan(loads)
        self.assertEqual(len(new.candidates), 1)
        self.assertEqual(new.candidates[0].paperless_id, 1)
        self.assertEqual(new, plan(loads))

        source_uuid = str(uuid4())
        paperless = {"base": "http://paperless.example.invalid", "token": "synthetic"}
        with closing(PaperlessReader(**paperless)) as reader:
            live = reader.authorized_document(source_scope(policy), 1, reader.tags())
        previous = replace(live, raw={name: value for name, value in live.raw.items() if name != "document_type"})
        self.assertNotEqual(previous.metadata_revision, live.metadata_revision)
        self.sql(dbname, """
            INSERT INTO documents.sources(id,paperless_id,title,sensitivity,state,content_fingerprint,metadata_revision,
                route_revision,activation_run_id)
            VALUES (%s,1,'Synthetic pre-existing index','technical','active',%s,%s,1,'original-run')
        """, (source_uuid, live.fingerprint, previous.metadata_revision))
        window_hash = hashlib.sha256(TEXT.encode()).hexdigest()
        self.sql(dbname, """
            INSERT INTO documents.chunks(source_id,chunk_no,page_no,content,content_hash)
            VALUES (%s,1000,1,%s,%s)
        """, (source_uuid, TEXT, window_hash))
        matching, different = str(uuid4()), str(uuid4())
        matching_review = str(uuid4())
        payload = FixtureGPU().extract(instructions="", text=TEXT, physical_page=1, schema={"properties": {"entities": {}}})
        entity = {name: value for name, value in payload[0]["entities"][0].items() if name != "evidence"}
        for entity_id, quote in ((matching, QUOTE), (different, "caudal de 25 litros")):
            start = TEXT.index(quote)
            self.sql(dbname, """
                INSERT INTO core.documented_entities(pif_project,pif_pipeline,pif_target,record_type,entity_id,source_id,
                    source_revision,source_hash,paperless_document_id,physical_page,evidence_quote,evidence_start,evidence_end,
                    validation_state,documentary_status,extraction_run_id,model_revision,payload)
                VALUES ('fixture','fixture','entities','home.equipment.v1',%s,%s,%s,%s,1,1,%s,%s,%s,
                        'proposed','documented','original-run',%s,%s)
            """, (entity_id, source_uuid, live.fingerprint, window_hash, quote, start, start + len(quote),
                  MODELS[CHAT_MODEL], Json(entity)))
        for review, entity_id, run, decision, actor, timestamp in (
            (str(uuid4()), matching, "original-run", "rejected", "reviewer-prior", "2026-03-01T10:00:00Z"),
            (matching_review, matching, "original-run", "documentary_confirmed", "reviewer-current", "2026-03-02T10:00:00Z"),
            (str(uuid4()), different, "original-run", "conflict", "reviewer-quote", "2026-03-02T10:00:00Z"),
            (str(uuid4()), str(uuid4()), "old-run", "documentary_confirmed", "reviewer-old", "2026-01-01T10:00:00Z"),
        ):
            self.sql(dbname, """
                INSERT INTO ingestion.documentary_reviews(id,source_id,record_type,pif_project,pif_pipeline,pif_target,
                    entity_id,source_revision,extraction_run_id,decision,actor,created_at)
                VALUES (%s,%s,'home.equipment.v1','fixture','fixture','entities',%s,%s,%s,%s,%s,%s)
            """, (review, source_uuid, entity_id, live.fingerprint, run, decision, actor, timestamp))
        archive = {**scoped_options, "database": database, "paperless": paperless, "quiesced": True}
        self.assertEqual(archive_documentary_reviews(**archive), {"archived": 4, "eligible_for_matching": 3})
        self.assertEqual(archive_documentary_reviews(**archive), {"archived": 0, "eligible_for_matching": 0})
        self.assertEqual(self.sql(dbname, """
            SELECT actor,paperless_version_id,metadata_revision FROM ingestion.documentary_review_history
            WHERE actor IN ('reviewer-current','reviewer-old') ORDER BY actor
        """), [("reviewer-current", 1, live.metadata_revision), ("reviewer-old", None, None)])
        self.assertEqual(plan(loads), IndexSelection((), (IndexTarget(1, UUID(source_uuid), None),)))
        run_dir = str(self.scratch / "verified_event")
        prepared = prepare(**scoped_options, load_ids=loads, paperless=paperless, page_policy={}, run_dir=run_dir,
                           max_documents=5)
        target, = prepared["targets"]
        self.assertRegex(target, r"^[0-9a-f]{32}$")
        self.assertEqual(Path(run_dir, "selection.json").stat().st_mode & 0o777, 0o600)
        self.assertEqual(prepare(**scoped_options, load_ids=loads, paperless=paperless, page_policy={}, run_dir=run_dir,
                                 max_documents=5), prepared)
        with self.assertRaisesRegex(ValueError, "work reference"):
            apply_target(action="stage", run_dir=run_dir, target=target, load_ids=empty, policy=policy, page_policy={})
        with self.assertRaisesRegex(ValueError, "work reference"):
            apply_target(action="stage", run_dir=run_dir, target=target, load_ids=loads, policy=policy,
                         page_policy={"extraction_pages": [2]})
        arrived = []
        original_embed = self.gpu.return_value.embed

        def rescan_during_inference(texts):
            arrived.extend(self.observe(policy, database, state))
            self.verify(policy, database, arrived)
            return original_embed(texts)

        stage_settings = dict(action="stage", policy=policy, database={**database, "username": writer},
                              state_dir=str(state), paperless=paperless, pdf_python=sys.executable,
                              page_policy={}, gpu_socket="/run/fixture/gpu.sock", gpu_relay_uid=1000)
        with patch.object(self.gpu.return_value, "embed", side_effect=rescan_during_inference):
            receipt = apply_target(run_dir=run_dir, target=target, load_ids=loads, **stage_settings)
        self.assertNotEqual(arrived, loads)
        with self.assertRaises(ObservationChanged):
            apply_target(action="publish", run_dir=run_dir, target=target, load_ids=loads,
                         **scoped_options, paperless=paperless, page_policy={}, receipt=receipt)
        loads = arrived
        run_dir = str(self.scratch / "later_verified_event")
        target, = prepare(**scoped_options, load_ids=loads, paperless=paperless, page_policy={}, run_dir=run_dir,
                          max_documents=5)["targets"]
        with patch.object(self.gpu.return_value, "extract", side_effect=AssertionError("Unexpected repeat inference")):
            self.assertEqual(apply_target(run_dir=run_dir, target=target, load_ids=loads, **stage_settings),
                             {**receipt, "existing": True})
        self.verify(policy, database, loads, [receipt])
        options = {**scoped_options, "paperless": paperless, "load_ids": loads, "paperless_id": 1}

        self.assertFalse(apply_target(action="publish", run_dir=run_dir, target=target, load_ids=loads,
                                      **scoped_options, paperless=paperless, page_policy={},
                                      receipt=receipt)["already_active"])
        self.assertTrue(activate_index(**options, page_policy={}, receipt=receipt)["already_active"])
        self.assertEqual(self.sql(dbname, """
            SELECT history_id::text,decision,actor,created_at= '2026-03-02T10:00:00Z'::timestamptz
            FROM ingestion.index_documentary_reviews
        """), [(matching_review, "documentary_confirmed", "reviewer-current", True)])
        with closing(connect(database, dbname)) as domain, domain.cursor() as cursor:
            cursor.execute("""
                INSERT INTO ingestion.documentary_review_history(id,origin_key,source_id,paperless_id,record_type,
                    source_fingerprint,decision,actor,created_at,room_id,asset_id,finish_id,original,evidence,
                    paperless_version_id,metadata_revision,route_revision)
                SELECT gen_random_uuid(),%s,source_id,paperless_id,record_type,source_fingerprint,
                    'conflict','ambiguous-fixture',created_at,NULL,NULL,NULL,original,evidence,
                    paperless_version_id,metadata_revision,route_revision
                FROM ingestion.documentary_review_history WHERE id=%s
            """, ("f" * 64, matching_review))
            cursor.execute("SELECT ingestion.carry_documentary_reviews(%s)", (receipt["batch_id"],))
            cursor.execute("SELECT count(*) AS reviews FROM ingestion.index_documentary_reviews")
            self.assertEqual(cursor.fetchone()["reviews"], 1)
            domain.rollback()
        self.assertEqual(self.sql(dbname, "SELECT content,page_no FROM documents.readable_chunks"), [(TEXT, 1)])
        self.assertEqual(self.sql(dbname, "SELECT public.vector_dims(embedding) FROM search.readable_embeddings"),
                         [(EMBEDDING_DIMENSIONS,)])
        self.assertEqual(self.sql(control, "SELECT state,index_batch_id::text FROM document_routes"),
                         [("active", receipt["batch_id"])])
        self.assertEqual(self.sql(control, "SELECT count(*) FROM audit_events"), [(1,)])
        self.assertEqual(plan(loads), IndexSelection((), ()))
        self.sql(control, "UPDATE document_routes SET fingerprint=NULL WHERE domain_id='home' AND paperless_id=1")
        self.assertEqual(plan(loads), IndexSelection((), (IndexTarget(1, UUID(source_uuid), None),)))
        self.sql(control, """
            UPDATE document_routes SET fingerprint=%s WHERE domain_id='home' AND paperless_id=1
        """, (self.sql(dbname, "SELECT content_fingerprint FROM documents.sources WHERE paperless_id=1")[0][0],))

        nonce = str(uuid4())
        self.sql(dbname, "UPDATE documents.sources SET reindex_nonce=%s WHERE id=%s", (nonce, source_uuid))
        expected_reindex = IndexSelection((), (IndexTarget(1, UUID(source_uuid), UUID(nonce)),))
        self.assertEqual(plan(loads), expected_reindex)
        next_receipt = self.stage(policy, database, writer, state, loads, 1, source_uuid, nonce)
        self.verify(policy, database, loads, [next_receipt])
        with patch("pdkp_knowledge.index_activation.mark_active", side_effect=ConnectionError("Lost control reply")):
            with self.assertRaisesRegex(ConnectionError, "Lost control reply"):
                activate_index(**options, page_policy={}, receipt=next_receipt)
        self.assertEqual(self.sql(control, "SELECT state,index_batch_id::text FROM document_routes"),
                         [("pending", next_receipt["batch_id"])])
        self.assertEqual(plan(loads), expected_reindex)
        self.assertFalse(activate_index(**options, page_policy={}, receipt=next_receipt)["already_active"])
        self.assertEqual(plan(loads), IndexSelection((), ()))
        with self.assertRaises(ObservationChanged):
            activate_index(**options, page_policy={}, receipt=receipt)
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM ingestion.index_publications"), [(2,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM ingestion.index_documentary_records"), [(2,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM ingestion.index_documentary_reviews"), [(1,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM documents.readable_chunks"), [(1,)])

        self.fixture.visible.remove(1)
        self.fixture.details.pop(1)
        revoked = self.observe(policy, database, state)
        self.verify(policy, database, revoked)
        self.assertEqual(plan(revoked), IndexSelection((1,), ()))
        self.assertEqual(revoke_index(**{**options, "load_ids": revoked}), {"revoked": True})
        self.assertEqual(revoke_index(**{**options, "load_ids": revoked}), {"revoked": True})
        self.assertEqual(plan(revoked), IndexSelection((), ()))
        self.assertEqual(self.sql(control, "SELECT state,index_batch_id FROM document_routes"), [("revoked", None)])
        self.assertEqual(self.sql(control, "SELECT count(*) FROM audit_events"), [(3,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM documents.readable_chunks"), [(0,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM documents.chunks WHERE source_id=%s", (source_uuid,)),
                         [(1,)])
        self.assertEqual(self.sql(dbname, "SELECT count(*) FROM ingestion.index_documentary_records"), [(2,)])

    @unittest.skipUnless(os.environ.get("PDKP_INDEX_FIXTURE_API") == "yes", "requires the offline application fixture")
    def test_rest_and_mcp_read_only_authorized_activated_generations(self):
        from index_read_fixture import check_read_paths

        control = "pdkp_control_api_fixture"
        self.sql("postgres", sql.SQL("CREATE DATABASE {}").format(sql.Identifier(control)))
        migrations = Path(os.environ["PDKP_INDEX_FIXTURE_MIGRATIONS"])
        for path in sorted((migrations / "control").glob("*.sql")):
            self.sql(control, path.read_text())
        domains = []
        for domain, identifier in (("home", 1), ("personal", 2)):
            policy, database, writer, state = self.domain(domain, "_api")
            for directory in ("migrations" if domain == "home" else "generic", "index"):
                for path in sorted((migrations / directory).glob("*.sql")):
                    self.sql(database["database"], path.read_text())
            config = {**policy, "id": domain, "embedding": {
                "provider": "ollama", "model": EMBEDDING_MODEL, "revision": MODELS[EMBEDDING_MODEL],
                "dimension": EMBEDDING_DIMENSIONS,
            }}
            config.pop("domain_id")
            adapter = "home" if domain == "home" else "generic"
            self.sql(control, """
                INSERT INTO domains(id,database_name,adapter,route_revision,configuration,enabled)
                VALUES (%s,%s,%s,1,%s,true)
            """, (domain, policy["database"], adapter, Json(config)))
            domains.append({**config, "adapter": adapter, "dsn_env": f"TEST_{domain.upper()}_DSN",
                            "migration_dsn_env": f"TEST_{domain.upper()}_DSN"})
            source_uuid = str(uuid4())
            paperless = {"base": "http://paperless.example.invalid", "token": "synthetic"}
            if domain == "personal":
                self.seed_personal_review(policy, database, control, paperless, source_uuid)
            loads = self.observe(policy, database, state)
            self.verify(policy, database, loads)
            receipt = self.stage(policy, database, writer, state, loads, identifier, source_uuid)
            self.verify(policy, database, loads, [receipt])
            self.assertFalse(activate_index(
                policy=policy, paperless=paperless,
                database=database, control_database={**self.common, "database": control}, control_database_name=control,
                page_policy={}, load_ids=loads, paperless_id=identifier, receipt=receipt,
            )["already_active"])
        check_read_paths(self, domains, control, TEXT, QUOTE)

    def seed_personal_review(self, policy, database, control, paperless, source_uuid):
        dbname = database["database"]
        with closing(PaperlessReader(**paperless)) as reader:
            live = reader.authorized_document(source_scope(policy), 2, reader.tags())
        self.sql(dbname, """
            INSERT INTO documents.sources(id,paperless_id,title,sensitivity,state,content_fingerprint,metadata_revision,
                route_revision,activation_run_id,paperless_version_id)
            VALUES (%s,2,'Synthetic old fact','restricted','active',%s,%s,1,'original-personal',2)
        """, (source_uuid, live.fingerprint, live.metadata_revision))
        window_hash = hashlib.sha256(TEXT.encode()).hexdigest()
        self.sql(dbname, """
            INSERT INTO documents.chunks(source_id,chunk_no,page_no,content,content_hash)
            VALUES (%s,1000,1,%s,%s)
        """, (source_uuid, TEXT, window_hash))
        verified, changed = str(uuid4()), str(uuid4())
        body = {"subject": "bomba Boreal", "predicate": "caudal", "value": "25 litros", "documentary_status": "documented"}
        for proposal, fingerprint in ((verified, live.fingerprint), (changed, "b" * 64)):
            self.sql(dbname, """
                INSERT INTO ingestion.proposals(id,source_id,entity_kind,proposed_data,source_fingerprint,evidence,
                    pif_project,pif_pipeline,pif_target)
                VALUES (%s,%s,'documentary_fact',%s,%s,%s,'fixture','fixture','facts')
            """, (proposal, source_uuid, Json(body), fingerprint, Json({
                "page": 1, "paperless_document_id": 2, "excerpt": QUOTE, "source_hash": window_hash,
                "pif_run_id": "original-personal",
            })))
            self.sql(dbname, """
                INSERT INTO ingestion.documentary_reviews(source_id,proposal_id,source_fingerprint,pif_run_id,decision,actor)
                VALUES (%s,%s,%s,'original-personal','confirmed',%s)
            """, (source_uuid, proposal, fingerprint, "reviewer-personal" if proposal == verified else "reviewer-stale"))
        self.assertEqual(archive_documentary_reviews(
            policy=policy, paperless=paperless, database=database, control_database_name=control,
            control_database={**self.common, "database": control}, quiesced=True,
        ), {"archived": 2, "eligible_for_matching": 1})
