import hashlib
import os
import unittest
from contextlib import contextmanager
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID

import psycopg2
from pdkp_intake.audit_drive import archive_snapshot, audit_archive, verify_targets
from pdkp_intake.ledger import Ledger
from pdkp_intake.paperless import ArchiveError, ArchivePolicy, PaperlessArchive
from pdkp_intake.publish_drive import publish_batch
from sources.pdkp_drive import PDF, DrivePayload

POLICY = ArchivePolicy(7, 23, (12, 19), (37,))
FOLDER = "scope-folder"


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
        self.originals = {}
        self.roots = {}
        self.writes = []
        self.lose_post_after_effect = True
        self.lose_patch_after_effect = True
        self.lose_post_before_effect = False
        self.lose_patch_before_effect = False
        self.hide_tasks = False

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
            if self.lose_patch_before_effect:
                self.lose_patch_before_effect = False
                raise ArchiveError("Missing response")
            doc = self.documents[int(path.split("/")[3])]
            doc.update(owner=json["owner"], permissions=json["set_permissions"])
            if self.lose_patch_after_effect:
                self.lose_patch_after_effect = False
                raise ArchiveError("Missing response")
            return None
        if method != "GET":
            raise AssertionError("Unexpected archive API method")
        if path == "/api/tasks/":
            if self.hide_tasks:
                return {"next": None, "results": []}
            return {"next": None, "results": [task for task in self.tasks
                    if task["owner"] == params["owner"]
                    and task["input_data"]["filename"].startswith(params["name"])
                    and ("task_id" not in params or task["task_id"] == params["task_id"])]}
        identifier = int(path.split("/")[3])
        if path.endswith("/root/"):
            return {"root_id": self.roots[identifier]}
        if path.endswith("/metadata/"):
            version, = (version for version in self.documents[identifier]["versions"] if version["id"] == params["version"])
            return {"has_archive_version": True, "original_checksum": version["checksum"],
                    "original_filename": version["original_filename"]}
        if not params or params["full_perms"] != "true" or "content" in params["fields"]:
            raise AssertionError("Archive read must request the sparse permission metadata")
        return self.documents[identifier]

    @contextmanager
    def download(self, method, url, *, params, stream, allow_redirects, **_):
        version = params["version"]
        assert method == "GET" and url.endswith(f"/api/documents/{self.roots[version]}/download/")
        assert params["original"] == "true" and stream and not allow_redirects
        data = self.originals.get(version)
        yield SimpleNamespace(status_code=404 if data is None else 200, headers={"X-Api-Version": "10"},
                              iter_content=lambda **_: iter((data[:5], data[5:])))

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
        self.originals[version_id] = stream.read()
        checksum = hashlib.sha256(self.originals[version_id]).hexdigest()
        self.documents[root_id]["versions"].insert(0, {"id": version_id, "checksum": checksum,
                                                      "version_label": data.get("version_label"),
                                                      "original_filename": name})
        native_task_id = str(UUID(int=version_id))
        self.tasks.append({"task_id": native_task_id, "task_type": "consume_file", "status": "success",
                           "owner": POLICY.publisher_user_id, "input_data": {"filename": name},
                           "result_data": {"document_id": version_id}, "related_document_ids": [version_id]})
        if self.lose_post_after_effect:
            self.lose_post_after_effect = False
            raise ArchiveError("Missing response")
        return native_task_id


class DrivePublicationPostgresTest(unittest.TestCase):
    def test_drive_audit_uses_only_the_approved_endpoints(self):
        targets = {"postgres": {"host": "db.prod.internal", "port": 5432, "database": "pdkp"},
                   "paperless": {"host": "paperless.prod.internal", "port": 8000}}
        dsn = "host=db.prod.internal port=5432 dbname=pdkp user=audit sslmode=verify-full"
        paperless = "http://paperless.prod.internal:8000"
        verify_targets(targets, dsn, paperless)
        for endpoint, url in ((dsn + " hostaddr=127.0.0.1", paperless),
                              (dsn.replace("dbname=pdkp", "dbname=dev"), paperless),
                              (dsn, paperless.replace("prod", "dev"))):
            with self.assertRaisesRegex(ValueError, "endpoints differ"):
                verify_targets(targets, endpoint, url)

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
                download_allowed boolean NOT NULL, visibility text NOT NULL, source_sha256 text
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
                return publish_batch(Ledger(session), archive, drive, FOLDER, "/unused", 1000)
            finally:
                session.close()

        def revise(version):
            with connection, connection.cursor() as cursor:
                cursor.execute("UPDATE pdkp_raw.drive_inventory SET drive_version = %s WHERE file_id = 'file-a'",
                               (version,))

        with (patch.object(archive, "_request", side_effect=paperless.request),
              patch.object(archive._session, "request", side_effect=paperless.download)):
            self.assertEqual(publish(), {"needs_review": 1})
            pending, = Ledger(connection).inflight()
            self.assertIsNone(pending.task_uuid)
            paperless.hide_tasks = True
            self.assertEqual(publish(), {"unconfirmed": 1})
            self.assertEqual(paperless.writes, [("POST", "/api/documents/post_document/")])
            paperless.hide_tasks = False
            paperless.lose_patch_before_effect = True
            self.assertEqual(publish(), {"needs_review": 1})
            finalizing, = Ledger(connection).inflight()
            self.assertEqual((finalizing.finalizing_root_id, paperless.documents[42]["owner"]), (42, 7))
            paperless.documents[42]["permissions"]["view"]["groups"] = [31]
            self.assertEqual(publish(), {"needs_review": 1})
            self.assertEqual(len(paperless.writes), 2)
            paperless.documents[42]["permissions"]["view"]["groups"] = []
            self.assertEqual(publish(), {"needs_review": 1})
            self.assertEqual(paperless.documents[42]["owner"], 23)
            paperless.hide_tasks = True  # The root was recorded before the owner transfer.
            self.assertEqual(publish(), {"archived": 1})
            paperless.hide_tasks = False
            self.assertEqual([method for method, _ in paperless.writes], ["POST", "PATCH", "PATCH"])

            revise("2")
            self.assertEqual(publish(), {"same_content": 1})
            self.assertEqual(len(paperless.writes), 3)
            same_content = archive_snapshot(connection)
            reused_at = same_content[0][0]["completed_at"]
            self.assertEqual(audit_archive(same_content, archive, (reused_at, reused_at), folder_id=FOLDER)["status"],
                             "PASS")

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
            paperless.lose_post_after_effect = True
            previous_writes = len(paperless.writes)
            self.assertEqual(publish(), {"needs_review": 1})
            pending, = Ledger(connection).inflight()
            self.assertEqual(pending.expected_root_id, 42)
            self.assertIsNone(pending.task_uuid)
            paperless.hide_tasks = True  # The response and native task record are both unavailable.
            version = paperless.documents[42]["versions"][0]
            filename = version["original_filename"]
            version["original_filename"] = "other_document.pdf"
            self.assertEqual(publish(), {"needs_review": 1})
            self.assertEqual(Ledger(connection).inflight(), [pending])
            version["original_filename"] = filename
            versions = paperless.documents[42]["versions"]
            versions.insert(0, {**version, "id": 99, "version_label": "manual-update"})
            self.assertEqual(publish(), {"needs_review": 1})
            self.assertEqual(Ledger(connection).inflight(), [pending])
            versions.pop(0)
            self.assertEqual(publish(), {"archived": 1})
            receipt = Ledger(connection).latest_completed("file-a")
            self.assertEqual((receipt.root_id, receipt.version_id, receipt.drive_version), (42, 44, "4"))
            self.assertEqual(paperless.writes[previous_writes:], [("POST", "/api/documents/42/update_version/")])
            paperless.hide_tasks = False

            snapshot = archive_snapshot(connection)
            rows, pending = snapshot
            finished = rows[0]["completed_at"]
            interval = (finished - timedelta(seconds=1), finished + timedelta(seconds=1))
            self.assertEqual(audit_archive(snapshot, archive, interval, folder_id=FOLDER), {
                "status": "PASS", "counts": {"eligible": 1, "verified_current": 1},
                "current_receipts_completed_in_run": 1, "issues": [],
            })
            self.assertEqual(audit_archive(snapshot, archive, interval, folder_id="other-folder")["issues"], [
                {"file_id": "file-a", "revision": "4", "issue": "receipt_outside_approved_folder"},
            ])
            original = paperless.originals.pop(receipt.version_id)
            self.assertEqual(audit_archive(snapshot, archive, interval, folder_id=FOLDER)["status"], "INCOMPLETE")
            paperless.originals[receipt.version_id] = b"!" + original[1:]
            self.assertEqual(audit_archive(snapshot, archive, interval, folder_id=FOLDER)["issues"], [
                {"file_id": "file-a", "revision": "4", "issue": "archive_requires_review"},
            ])
            paperless.originals[receipt.version_id] = original
            earlier = tuple(instant - timedelta(hours=1) for instant in interval)
            self.assertEqual(audit_archive(snapshot, archive, earlier, folder_id=FOLDER)["status"], "INCOMPLETE")
            self.assertEqual(audit_archive((rows + rows, pending), archive, interval, folder_id=FOLDER)["issues"], [
                {"file_id": "file-a", "revision": "4", "issue": "duplicate_inventory"},
            ])
            self.assertFalse(pending)

            revise("5")
            self.assertEqual(audit_archive(archive_snapshot(connection), archive, interval, folder_id=FOLDER)["issues"], [
                {"file_id": "file-a", "revision": "5", "issue": "current_revision_not_verified"},
            ])
            writes_before_audit = list(paperless.writes)
            with connection, connection.cursor() as cursor:
                cursor.execute("UPDATE pdkp_raw.drive_inventory SET visibility = 'unobserved'")
            preserved = audit_archive(archive_snapshot(connection), archive, interval, folder_id=FOLDER)
            self.assertEqual(preserved["counts"], {"unobserved": 1, "preserved_originals": 1})
            self.assertEqual(preserved["status"], "INCOMPLETE")
            self.assertEqual(paperless.writes, writes_before_audit)
            with connection, connection.cursor() as cursor:
                cursor.execute("UPDATE pdkp_raw.drive_inventory SET visibility = 'observed'")

            revise("5")
            drive.payload += b" fourth version"
            paperless.lose_post_before_effect = True
            self.assertEqual(publish(), {"needs_review": 1})
            write_count = len(paperless.writes)
            self.assertEqual(publish(), {"unconfirmed": 1})
            self.assertEqual(len(paperless.writes), write_count)
            self.assertIn({"file_id": "file-a", "revision": "5", "issue": "pending_publication"},
                          audit_archive(archive_snapshot(connection), archive, interval, folder_id=FOLDER)["issues"])

            with Ledger(connection).serial_writer():
                with self.assertRaisesRegex(ArchiveError, "Another Drive archive publisher is active"):
                    publish()
