import os
import unittest
from contextlib import closing
from tempfile import TemporaryDirectory
from unittest.mock import patch

import psycopg2
from dlt.pipeline.exceptions import PipelineStepFailed
from pipelines.paperless_inventory import committed_tables, load_paperless_inventory
from sources.pdkp_paperless_inventory import PaperlessReader

TAG_NAMES = {1: "Casa", 2: "Indexacao/Aprovada", 3: "Sensivel/Restrito", 4: "Pessoal/Aprovado"}


class PaperlessFixture:
    def __init__(self):
        self.details = {
            1: self.document(1, [1, 2]),
            2: self.document(2, [3, 4]),
        }
        self.archives = {1: True, 2: False}
        self.visible = [1, 2]
        self.incomplete = False
        self.calls = []

    @staticmethod
    def document(identifier, tags):
        return {"id": identifier, "tags": tags, "owner": 7, "title": "Private fixture title",
                "content": "Private fixture OCR", "versions": [{"id": identifier, "checksum": "a" * 64}]}

    def get(self, reader, path, *, params=None, document_detail=False):
        self.calls.append((reader._session.headers["Authorization"], path, params))
        if path == "/api/tags/":
            assert params["fields"] == "id,name"
            return {"count": len(TAG_NAMES), "next": None,
                    "results": [{"id": i, "name": name} for i, name in TAG_NAMES.items()]}
        if path == "/api/documents/":
            assert params["fields"] == "id"
            if self.incomplete:
                return {"count": 2, "next": None, "results": [{"id": 2}]}
            return {"count": len(self.visible), "next": None, "results": [{"id": i} for i in self.visible]}
        identifier = int(path.split("/")[3])
        if path.endswith("/metadata/"):
            version = self.details[identifier]["versions"][0]
            return {"has_archive_version": self.archives[identifier], "original_checksum": version["checksum"]}
        detail = self.details.get(identifier)
        if detail is None:
            assert document_detail
            return None
        if params == {"fields": "id,tags,owner"}:
            return {key: detail[key] for key in ("id", "tags", "owner")}
        assert params == {"full_perms": "true"}
        return detail


class PaperlessInventoryPostgresTest(unittest.TestCase):
    @unittest.skipUnless("PDKP_PAPERLESS_FIXTURE_PORT" in os.environ, "requires disposable PostgreSQL")
    def test_domain_scope_revision_recovery_and_complete_scan_before_revoking(self):
        common = {"host": "127.0.0.1", "port": int(os.environ["PDKP_PAPERLESS_FIXTURE_PORT"]),
                  "username": "pdkp_fixture", "password": os.environ["PDKP_PAPERLESS_FIXTURE_PASSWORD"]}

        def db(target):
            return psycopg2.connect(host=common["host"], port=common["port"], user=common["username"],
                                    password=common["password"], dbname=target)

        home, personal, empty = "pdkp_fixture_home", "pdkp_fixture_personal", "pdkp_fixture_empty"
        with closing(db("postgres")) as admin:
            admin.autocommit = True
            with admin.cursor() as cursor:
                cursor.execute("CREATE DATABASE pdkp_fixture_home")
                cursor.execute("CREATE DATABASE pdkp_fixture_personal")
                cursor.execute("CREATE DATABASE pdkp_fixture_empty")

        def policy(domain, database, *, owner=7, route_revision=1):
            restricted = domain == "personal"
            return {"domain_id": domain, "database": database, "route_revision": route_revision,
                    "processing_profile": "paperless-archive-pages-ai-v1", "allow_restricted": restricted,
                    "sensitivity": "restricted" if restricted else "technical", "route": {
                        "require_all_tags": ["Sensivel/Restrito"] if restricted else ["Casa"],
                        "deny_any_tags": ["Rever/Indexacao"], "approved_owner_ids": [owner],
                        "approval_tag": "Pessoal/Aprovado" if restricted else "Indexacao/Aprovada",
                    }}

        def run(domain, database, **overrides):
            with TemporaryDirectory() as working_dir:
                return load_paperless_inventory(policy=policy(domain, database, **overrides),
                                                paperless={"base": "http://paperless.example.invalid", "token": domain},
                                                credentials={**common, "database": database}, state_dir=working_dir)

        def rows(database, statement):
            with closing(db(database)) as conn, conn.cursor() as cursor:
                cursor.execute(statement)
                return cursor.fetchall()

        def sources(database):
            return rows(database, "SELECT paperless_id,status,paperless_version_id,content_fingerprint "
                        "FROM pdkp_raw.paperless_sources ORDER BY paperless_id")

        def scans(database):
            return rows(database, "SELECT visible_approved,changes FROM pdkp_raw.paperless_scans ORDER BY observed_at")

        fixture = PaperlessFixture()
        with patch.object(PaperlessReader, "get", autospec=True, side_effect=fixture.get):
            run("home", empty, owner=8)
            self.assertEqual(sources(empty), [])
            self.assertEqual(scans(empty), [(0, 0)])
            fixture.calls.clear()
            first = run("home", home)
            self.assertTrue(first.loads_ids)
            self.assertEqual(committed_tables(first), ["paperless_scans", "paperless_sources"])
            self.assertTrue(run("personal", personal).loads_ids)
            self.assertEqual([(i, state, version) for i, state, version, _ in sources(home)], [(1, "ready", 1)])
            self.assertEqual([(i, state, version) for i, state, version, _ in sources(personal)],
                             [(2, "awaiting_archive", 2)])
            detail_calls = {(token, path) for token, path, args in fixture.calls if args == {"full_perms": "true"}}
            self.assertEqual(detail_calls, {("Token home", "/api/documents/1/"), ("Token personal", "/api/documents/2/")})

            unchanged = run("home", home)
            self.assertTrue(unchanged.loads_ids)
            self.assertEqual(committed_tables(unchanged), ["paperless_scans"])
            self.assertEqual(scans(home), [(1, 1), (1, 0)])

            fixture.visible.remove(1)  # A list omission alone is not a revocation.
            run("home", home)
            self.assertEqual(sources(home)[0][1], "ready")
            self.assertEqual(scans(home)[-1], (1, 0))

            fixture.details[1]["versions"] = [{"id": 3, "checksum": "b" * 64}]
            before = sources(home)[0][3]
            run("home", home)
            self.assertEqual(sources(home), [(1, "ready", 3, before)])
            self.assertEqual(scans(home)[-1], (1, 1))

            fixture.incomplete = True
            del fixture.details[1]
            with self.assertRaisesRegex(PipelineStepFailed, "pagination is incomplete"):
                run("home", home)
            self.assertEqual(sources(home), [(1, "ready", 3, before)])
            self.assertEqual(len(scans(home)), 4)

            fixture.incomplete = False
            run("home", home)
            self.assertEqual(sources(home), [(1, "revoked", None, None)])
            self.assertEqual(scans(home)[-1], (0, 1))
            run("home", home)
            self.assertEqual(scans(home)[-1], (0, 0))
            self.assertEqual(sources(personal)[0][1], "awaiting_archive")

            fixture.archives[2] = True
            run("personal", personal)
            self.assertEqual(sources(personal)[0][1], "ready")
            with self.assertRaisesRegex(PipelineStepFailed, "changed without a newer revision"):
                run("personal", personal, owner=8)
            self.assertEqual(sources(personal)[0][1], "ready")
            run("personal", personal, owner=8, route_revision=2)
            self.assertEqual(sources(personal), [(2, "revoked", None, None)])

            fixture.details[1] = fixture.document(1, [1, 2])
            fixture.visible.append(1)
            run("home", home)
            self.assertEqual(sources(home), [(1, "ready", 1, before)])
