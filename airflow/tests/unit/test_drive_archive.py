import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from deployment_fixture import approved_project

with patch("pdkp_airflow.deployment.project_for", return_value=approved_project()):
    from dags.ingestion import drive_archive as intake_dag


class DriveArchiveDagTest(unittest.TestCase):
    def setUp(self):
        # The factory already appeared at import time in the real DAG parser.
        self.dag = intake_dag.drive_archive()
        self.inventory = self.dag.get_task("inventory")
        self.publish = self.dag.get_task("publish")
        self.working_dir = TemporaryDirectory()
        self.addCleanup(self.working_dir.cleanup)
        config = {"drive": {"folder_id": "fixture", "oauth": {}},
                  "drive_proxies": {"oauth": "http://proxy-fixture:31281", "api": "http://proxy-fixture:31282"},
                  "archive": {"paperless": {"base": "http://pdkp-paperless-api:8000"},
                              "policy": {}, "max_bytes": 1024}}
        self.settings = patch.object(intake_dag, "settings", return_value=(Path("/fixture/python"),
                                     Path(self.working_dir.name), config))
        self.postgres = patch.object(intake_dag, "postgres", return_value=({}, {}))
        self.settings.start()
        self.postgres.start()
        self.lineage = self.enterContext(patch.object(intake_dag, "emit_dataset_lineage"))
        self.addCleanup(self.settings.stop)
        self.addCleanup(self.postgres.stop)

    def test_schedule_dependencies_pool_and_gate(self):
        self.assertEqual(self.dag.dag_id, "pdkp.documents.drive_archive")
        self.assertEqual(self.dag.max_active_runs, 1)
        self.assertFalse(self.dag.catchup)
        self.assertTrue(self.dag.is_paused_upon_creation)
        self.assertEqual(self.inventory.downstream_task_ids, {"publish"})
        for task in self.dag.tasks:
            self.assertEqual(task.pool, "pdkp_intake")
            self.assertIs(task._pre_execute_hook, intake_dag.assert_resources_ready)
            self.assertFalse(task.do_xcom_push)

    def test_disabled_activation_cannot_read_inputs(self):
        self.settings.stop()
        with patch.object(intake_dag.Variable, "get", return_value=None):
            with self.assertRaises(AirflowSkipException):
                self.inventory.python_callable(outlet_events={})

    def test_missing_proxy_binding_blocks_before_reading_credentials(self):
        self.settings.stop()
        deployment = intake_dag.DEPLOYMENT
        with (patch.object(deployment, "runtime", return_value=({}, {})),
              patch.object(deployment, "path", return_value=Path(self.working_dir.name)),
              patch.object(deployment, "private_json") as private):
            with self.assertRaisesRegex(AirflowFailException, "HTTPS proxy binding"):
                self.inventory.python_callable(outlet_events={})
        private.assert_not_called()

    def test_postgres_options_cannot_override_the_approved_target(self):
        self.postgres.stop()
        connection = SimpleNamespace(conn_type="postgres", host="postgres", port=5432,
                                     schema=intake_dag.RAW_TARGET[2], extra_dejson={"sslmode": "verify-full",
                                                                                "dbname": "other-database"})
        with patch.object(intake_dag.Connection, "get", return_value=connection):
            with self.assertRaises(AirflowFailException):
                intake_dag.postgres("pdkp_postgres_archive")

    def test_inventory_asset_requires_committed_inventory(self):
        outlet = Mock()
        with patch.object(intake_dag, "execute", return_value=(0, {"load_ids": ["1"], "inventory_loaded": False})):
            self.inventory.python_callable(outlet_events={intake_dag.INVENTORY_OUTPUT: outlet})
        outlet.add.assert_not_called()
        with patch.object(intake_dag, "execute", return_value=(0, {"load_ids": ["1"], "inventory_loaded": True})):
            self.inventory.python_callable(outlet_events={intake_dag.INVENTORY_OUTPUT: outlet})
        outlet.add.assert_called_once_with(intake_dag.RAW_INVENTORY, extra={"load_packages": 1})
        self.lineage.assert_called_with(inputs=[intake_dag.DRIVE_LINEAGE])

    def test_pending_and_failed_publication_do_not_emit_assets(self):
        outlet = Mock()
        events = {intake_dag.ARCHIVE_OUTPUT: outlet}
        with patch.object(intake_dag, "execute", return_value=(0, {"submitted": 1, "pending": 1})):
            self.publish.python_callable(outlet_events=events)
        self.lineage.assert_called_once_with(inputs=[intake_dag.DRIVE_LINEAGE], outputs=None)
        with patch.object(intake_dag, "execute", return_value=(1, {"archived": 1, "unconfirmed": 1})):
            with self.assertRaisesRegex(RuntimeError, "requires reconciliation"):
                self.publish.python_callable(outlet_events=events)
        outlet.add.assert_not_called()
        self.assertEqual(self.lineage.call_count, 1)

    def test_confirmed_receipts_and_archive_emit_distinct_assets(self):
        outlet = Mock()
        events = {intake_dag.ARCHIVE_OUTPUT: outlet}
        with patch.object(intake_dag, "execute", return_value=(0, {"same_content": 1})):
            self.publish.python_callable(outlet_events=events)
        outlet.add.assert_called_once_with(intake_dag.PUBLICATIONS, extra={"receipts": 1})
        outlet.reset_mock()
        with patch.object(intake_dag, "execute", return_value=(0, {"archived": 1, "same_content": 2})):
            self.publish.python_callable(outlet_events=events)
        self.assertEqual(outlet.add.call_count, 2)
        outlet.add.assert_any_call(intake_dag.PAPERLESS, extra={"archived": 1})
        outlet.add.assert_any_call(intake_dag.PUBLICATIONS, extra={"receipts": 3})
        self.lineage.assert_called_with(inputs=[intake_dag.DRIVE_LINEAGE], outputs=[intake_dag.PAPERLESS_LINEAGE])
        self.assertEqual(intake_dag.DRIVE_LINEAGE.name, "approved-root")
        self.assertEqual(intake_dag.PAPERLESS_LINEAGE.name, "api/documents")
