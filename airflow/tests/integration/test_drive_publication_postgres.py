import hashlib
import os
import unittest
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from uuid import UUID

import psycopg2
from pdkp_intake.ledger import Ledger
from pdkp_intake.paperless import ArchiveError, ArchivePolicy, PaperlessArchive
from pdkp_intake.publish_drive import publish_batch
from sources.pdkp_drive import PDF, DrivePayload

POLICY = ArchivePolicy(7, 23, (12, 19), (37,))


class DriveFixture:
    payload = b"%PDF-1.7 first fixture"

    def folders(self, folder_id):
        return {folder_id}

    @contextmanager
    def download(self, *args, **kwargs):
        checksum = hashlib.sha256(self.payload).hexdigest()
        with BytesIO(self.payload) as stream:
            yield DrivePayload(stream, "Fixture document", PDF, ".pdf", checksum, len(self.payload))


class PaperlessFixture:
    def __init__(self):
        self.tasks = []
        self.documents = {}
        self.roots = {}
        self.writes = []
        self.lose_post_after_effect = True
        self.lose_patch_after_effect = True
        self.lose_post_before_effect = False

    def request(self, method, path, *, params=None, files=None, data=None, json=None, read_body=True):
        if method == "POST":
            self.writes.append((method, path))
            if self.lose_post_before_effect:
                raise ArchiveError("Missing response")
            return self.consume(path, files, data)
        if method == "PATCH":
            self.writes.append((method, path))
            if read_body:
                raise AssertionError("Owner transfer must discard the response body")
            doc = self.documents[int(path.split("/")[3])]
            doc.update(owner=json["owner"], permissions=json["set_permissions"])
            if self.lose_patch_after_effect:
                self.lose_patch_after_effect = False
                raise ArchiveError("Missing response")
            return None
        if method != "GET":
            raise AssertionError("Unexpected archive API method")
        if path == "/api/tasks/":
            return {"next": None, "results": [task for task in self.tasks
                    if task["owner"] == params["owner"]
                    and task["input_data"]["filename"].startswith(params["name"])
                    and ("task_id" not in params or task["task_id"] == params["task_id"])]}
        identifier = int(path.split("/")[3])
        if path.endswith("/root/"):
            return {"root_id": self.roots[identifier]}
        if path.endswith("/metadata/"):
            return {"has_archive_version": True}
        if not params or params["full_perms"] != "true" or "content" in params["fields"]:
            raise AssertionError("Archive read must request the sparse permission metadata")
        return self.documents[identifier]

    def consume(self, path, files, data):
        name, stream, _ = files["document"]
        version_id = 42 + len(self.tasks)
        if path == "/api/documents/post_document/":
            root_id = version_id
            self.documents[root_id] = {"id": root_id, "owner": POLICY.publisher_user_id, "tags": data["tags"],
                                       "versions": [], "permissions": {
                                           action: {"users": [], "groups": []} for action in ("view", "change")}}
        else:
            root_id = int(path.split("/")[3])
        self.roots[version_id] = root_id
        checksum = hashlib.sha256(stream.read()).hexdigest()
        self.documents[root_id]["versions"].insert(0, {"id": version_id, "checksum": checksum})
        native_task_id = str(UUID(int=version_id))
        self.tasks.append({"task_id": native_task_id, "task_type": "consume_file", "status": "success",
                           "owner": POLICY.publisher_user_id, "input_data": {"filename": name},
                           "result_data": {"document_id": version_id}, "related_document_ids": [version_id]})
        if self.lose_post_after_effect:
            self.lose_post_after_effect = False
            raise ArchiveError("Missing response")
        return native_task_id


class DrivePublicationPostgresTest(unittest.TestCase):
    @unittest.skipUnless("PDKP_ARCHIVE_FIXTURE_PORT" in os.environ, "requires disposable PostgreSQL")
    def test_receipts_deduplication_versions_and_uncertain_responses(self):
        credentials = {"host": "127.0.0.1", "port": int(os.environ["PDKP_ARCHIVE_FIXTURE_PORT"]),
                       "dbname": "pdkp_archive_fixture", "user": "pdkp_fixture",
                       "password": os.environ["PDKP_ARCHIVE_FIXTURE_PASSWORD"]}
        connection = psycopg2.connect(**credentials)
        self.addCleanup(connection.close)
        ledger_sql = Path(__file__).resolve().parents[2] / "scripts/sql/001_drive_publications.sql"
        with connection, connection.cursor() as cursor:
            cursor.execute(ledger_sql.read_text())
            cursor.execute("CREATE SCHEMA pdkp_raw")
            cursor.execute("""CREATE TABLE pdkp_raw.drive_inventory (
                file_id text PRIMARY KEY, drive_version text NOT NULL, mime_type text NOT NULL,
                download_allowed boolean NOT NULL, visibility text NOT NULL
            )""")
            cursor.execute("INSERT INTO pdkp_raw.drive_inventory VALUES ('file-a', '1', %s, true, 'observed')", (PDF,))

        paperless = PaperlessFixture()
        drive = DriveFixture()
        archive = PaperlessArchive("https://paperless.example.invalid", "fixture", POLICY)
        self.addCleanup(archive.close)

        def publish():
            # A fresh DB session represents an independent Airflow task attempt.
            session = psycopg2.connect(**credentials)
            try:
                return publish_batch(Ledger(session), archive, drive, "scope-folder", "/unused", 1000)
            finally:
                session.close()

        def revise(version):
            with connection, connection.cursor() as cursor:
                cursor.execute("UPDATE pdkp_raw.drive_inventory SET drive_version = %s WHERE file_id = 'file-a'",
                               (version,))

        with patch.object(archive, "_request", side_effect=paperless.request):
            self.assertEqual(publish(), {"needs_review": 1})
            pending, = Ledger(connection).inflight()
            self.assertIsNone(pending.task_uuid)
            self.assertEqual(publish(), {"needs_review": 1})
            finalizing, = Ledger(connection).inflight()
            self.assertEqual((finalizing.finalizing_root_id, paperless.documents[42]["owner"]), (42, 23))
            self.assertEqual(publish(), {"archived": 1})
            self.assertEqual(len(paperless.writes), 2)

            revise("2")
            self.assertEqual(publish(), {"same_content": 1})
            self.assertEqual(len(paperless.writes), 2)

            revise("3")
            drive.payload += b" second version"
            self.assertEqual(publish(), {"submitted": 1})
            self.assertEqual(publish(), {"archived": 1})
            receipt = Ledger(connection).latest_completed("file-a")
            self.assertEqual((receipt.root_id, receipt.version_id, receipt.drive_version), (42, 43, "3"))
            self.assertEqual(paperless.writes[-1], ("POST", "/api/documents/42/update_version/"))
            self.assertEqual(publish(), {})

            revise("4")
            drive.payload += b" third version"
            paperless.lose_post_before_effect = True
            self.assertEqual(publish(), {"needs_review": 1})
            write_count = len(paperless.writes)
            self.assertEqual(publish(), {"unconfirmed": 1})
            self.assertEqual(len(paperless.writes), write_count)

            with Ledger(connection).serial_writer():
                with self.assertRaisesRegex(ArchiveError, "Another Drive archive publisher is active"):
                    publish()
