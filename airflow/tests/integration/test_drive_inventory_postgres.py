import os
import tempfile
import unittest
from unittest.mock import patch

import psycopg2
from dlt.pipeline.exceptions import PipelineStepFailed
from pipelines.drive_inventory import inventory_loaded, load_drive_inventory
from sources.pdkp_drive import FOLDER


class DriveInventoryPostgresTest(unittest.TestCase):
    @unittest.skipUnless("PDKP_DRIVE_FIXTURE_PORT" in os.environ, "requires disposable PostgreSQL")
    def test_merge_and_checkpoints_survive_a_clean_work_directory(self):
        root_id = "fixture-folder"
        credentials = {
            "host": "127.0.0.1",
            "port": int(os.environ["PDKP_DRIVE_FIXTURE_PORT"]),
            "database": "pdkp_inventory_fixture",
            "username": "pdkp_fixture",
            "password": os.environ["PDKP_DRIVE_FIXTURE_PASSWORD"],
        }
        rows = [{"id": "fixture-file", "parents": [root_id], "trashed": False,
                 "version": "1", "mimeType": "application/pdf"}]
        incomplete = False

        def get(path, params):
            if path == f"files/{root_id}":
                return {"id": root_id, "mimeType": FOLDER, "trashed": False}
            return {"files": rows, "incompleteSearch": incomplete}

        def run():
            with tempfile.TemporaryDirectory() as working_dir:
                return load_drive_inventory(folder_id=root_id, oauth={}, credentials=credentials,
                                            state_dir=working_dir)

        def inventory():
            with database.cursor() as cursor:
                cursor.execute("SELECT file_id, visibility, drive_version FROM pdkp_raw.drive_inventory")
                return cursor.fetchall()

        database_credentials = {k: v for k, v in credentials.items() if k != "username"}
        database = psycopg2.connect(user="pdkp_fixture", **database_credentials)
        self.addCleanup(database.close)
        database.autocommit = True

        with patch("pipelines.drive_inventory.DriveAPI") as drive:
            drive.return_value.get = get
            initial = run()
            self.assertTrue(initial.loads_ids)
            self.assertTrue(inventory_loaded(initial))
            self.assertEqual(inventory(), [("fixture-file", "observed", "1")])
            unchanged = run()
            self.assertFalse(unchanged.loads_ids)
            self.assertFalse(inventory_loaded(unchanged))

            rows[0]["version"] = "2"
            incomplete = True
            with self.assertRaisesRegex(PipelineStepFailed, "Incomplete Drive listing"):
                run()
            self.assertEqual(inventory(), [("fixture-file", "observed", "1")])

            incomplete = False
            self.assertTrue(run().loads_ids)
            self.assertEqual(inventory(), [("fixture-file", "observed", "2")])
            rows.clear()
            self.assertTrue(run().loads_ids)
            self.assertEqual(inventory(), [("fixture-file", "unobserved", "2")])
            self.assertFalse(run().loads_ids)
