import sys
import unittest
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

from airflow.sdk import Asset
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from deployment_fixture import approved_project

with patch("pdkp_airflow.deployment.project_for", return_value=approved_project()):
    from dags.ingestion import paperless_reconcile as reconcile


def route_event(dag_id, load_ids, timestamp, *, event_id=1):
    return SimpleNamespace(id=event_id, source_dag_run=SimpleNamespace(dag_id=dag_id), timestamp=timestamp,
                           extra={"load_ids": load_ids, "tests_passed": 3})


class PaperlessReconcileDagTest(unittest.TestCase):
    def setUp(self):
        self.working_dir = TemporaryDirectory()
        self.addCleanup(self.working_dir.cleanup)
        self.state = Path(self.working_dir.name)
        self.home = reconcile.make_domain_dag("home")
        self.personal = reconcile.make_domain_dag("personal")

    def test_only_confirmed_scan_supersession_skips_work(self):
        with patch.object(reconcile.subprocess, "run", return_value=SimpleNamespace(
            stdout='{"scan_superseded": true}', returncode=0,
        )):
            with self.assertRaisesRegex(AirflowSkipException, "newer Paperless scan"):
                reconcile.run_module(Path(sys.executable), reconcile.INDEX_MODULE, {})
        with patch.object(reconcile.subprocess, "run", return_value=SimpleNamespace(
            stdout='{"scan_superseded": true}', returncode=1,
        )):
            with self.assertRaisesRegex(RuntimeError, "exit 1"):
                reconcile.run_module(Path(sys.executable), reconcile.INDEX_MODULE, {})

    def test_domain_dags_have_distinct_pools_and_fixed_dependencies(self):
        self.assertNotEqual(self.home.dag_id, self.personal.dag_id)
        for domain, dag in (("home", self.home), ("personal", self.personal)):
            self.assertEqual(dag.dag_id, f"pdkp.{domain}.reconcile_paperless")
            self.assertTrue(dag.is_paused_upon_creation)
            self.assertEqual(dag.max_active_runs, 1)
            self.assertEqual(dag.get_task("inventory").downstream_task_ids, {"validate_routes"})
            for task in dag.tasks:
                self.assertEqual(task.pool, f"pdkp_{domain}_reconcile")
                self.assertEqual(task.do_xcom_push, task.task_id == "inventory")
                self.assertIs(task._pre_execute_hook, reconcile.assert_resources_ready)

    def test_disabled_domain_cannot_read_private_config_or_database(self):
        with patch.object(reconcile.Variable, "get", return_value=None), patch.object(reconcile, "access_path") as access:
            with self.assertRaises(AirflowSkipException):
                self.home.get_task("inventory").python_callable(outlet_events={})
        access.assert_not_called()

    def test_cross_domain_connection_cannot_be_used(self):
        personal_for_home = SimpleNamespace(conn_type="postgres", host="postgres", port=5432,
                                           schema="pdkp_airflow_conformance_personal",
                                           login="pdkp_conformance_personal_inventory",
                                           extra_dejson={"sslmode": "verify-full"})
        with patch.object(reconcile.Connection, "get", return_value=personal_for_home) as provider:
            with self.assertRaises(AirflowFailException):
                reconcile.postgres("home", "inventory", "pdkp_airflow_conformance_home")
        provider.assert_called_once_with("pdkp_home_inventory")

    def test_domain_settings_accept_catalogued_personal_sensitivity(self):
        profile = {"dlt_python": sys.executable}
        with (patch.object(reconcile.DEPLOYMENT, "runtime", return_value=(profile, {})),
              patch.object(reconcile, "access_path", return_value=self.state),
              patch.object(reconcile, "private_json") as private):
            for domain, sensitivity, allowed in (("home", "technical", True), ("home", "restricted", False),
                                                 ("personal", "technical", True), ("personal", "restricted", True),
                                                 ("personal", "unreviewed", False)):
                with self.subTest(domain=domain, sensitivity=sensitivity):
                    database = reconcile.DOMAIN_TARGETS[domain][2]
                    policy = {"domain_id": domain, "database": database, "sensitivity": sensitivity}
                    private.return_value = {"policy": policy}
                    if allowed:
                        self.assertEqual(reconcile.settings(domain, database)[-1], policy)
                    else:
                        with self.assertRaisesRegex(AirflowFailException, "reviewed domain"):
                            reconcile.settings(domain, database)

    def test_paperless_keeps_network_destination_and_lineage_scope_separate(self):
        project = approved_project()
        for environment in ("development", "production"):
            project["environment"] = environment
            for envelope in project["resource_envelopes"]:
                envelope["environment"] = environment
            with patch("pdkp_airflow.deployment.project_for", return_value=project):
                deployment = reconcile.Deployment(reconcile.ROOT)
            reader = {"base": "http://pdkp-paperless-api:8000", "token": "synthetic-only"}
            self.assertIs(deployment.verify_paperless(reader), reader)
            self.assertEqual(deployment.paperless_namespace(), f"paperless://pdkp-paperless-api:8000/{environment}")
            for base in ("http://paperless-other-instance:8000", "http://pdkp-paperless-api:8080"):
                with self.assertRaisesRegex(AirflowFailException, "reviewed target"):
                    deployment.verify_paperless({**reader, "base": base})

    def test_inventory_reads_own_domain_and_emits_committed_tables_only(self):
        task = self.home.get_task("inventory")
        sink = Mock()
        policy = {"domain_id": "home", "route_revision": 1}
        reader = {"base": "http://pdkp-paperless-api:8000", "token": "synthetic-only"}
        with (patch.object(reconcile, "settings", return_value=({}, Path("/fixture/python"), self.state, self.state,
                                                               policy)),
              patch.object(reconcile, "private_json", return_value={"paperless": reader}) as private,
              patch.object(reconcile, "postgres", return_value={"database": "pdkp_airflow_conformance_home"}) as pg,
              patch.object(reconcile, "emit_dataset_lineage") as lineage,
              patch.object(reconcile, "run_module", return_value={"load_ids": ["test"], "tables": ["paperless_scans"]})
              as run):
            self.assertEqual(task.python_callable(outlet_events={task.outlets[0]: sink}), ["test"])
        private.assert_called_once_with(self.state, "reader.json")
        self.assertEqual([call.args for call in pg.call_args_list], [
            ("home", "inventory", "pdkp_airflow_conformance_home"), ("home", "index_control", reconcile.CONTROL_DB),
        ])
        self.assertEqual(run.call_args.args[2]["policy"], policy)
        self.assertEqual(run.call_args.args[2]["control_database_name"], reconcile.CONTROL_DB)
        self.assertEqual(sink.add.call_count, 1)
        self.assertTrue(sink.add.call_args.args[0].uri.endswith("/pdkp_raw/paperless_scans"))
        lineage.assert_called_once_with(inputs=[reconcile.PAPERLESS_LINEAGE])
        self.assertEqual(reconcile.PAPERLESS_LINEAGE.name, "api/documents")

    def test_quality_failure_cannot_emit_a_domain_route_asset(self):
        task = self.personal.get_task("validate_routes")
        sink = Mock()
        policy = {"domain_id": "personal", "route_revision": 1}
        profile = {"dbt_binary": "/fixture/dbt"}
        with (patch.object(reconcile, "settings", return_value=(profile, Path("/fixture/python"), self.state,
                                                               self.state, policy)),
              patch.object(reconcile, "postgres", return_value={}) as pg,
              patch.object(reconcile, "get_current_context", return_value={"run_id": "fixture", "ti":
                                                                          SimpleNamespace(try_number=2)}),
              patch.object(reconcile, "run_module", return_value={"validated": True, "tests_passed": 0}) as invoke):
            with self.assertRaisesRegex(RuntimeError, "successful dbt quality tests"):
                task.python_callable(["1234.5"], outlet_events={task.outlets[0]: sink})
            sink.add.assert_not_called()
            invoke.return_value = {"validated": True, "tests_passed": 6}
            with self.assertRaisesRegex(RuntimeError, "receipt in the domain catalogue"):
                task.python_callable(["1234.5"], outlet_events={alias: sink for alias in task.outlets})
            sink.add.assert_not_called()
            invoke.side_effect = [{"validated": True, "tests_passed": 6}, {"recorded": True}]
            catalogue_sink = Mock()
            task.python_callable(["1234.5"], outlet_events={task.outlets[0]: sink, task.outlets[1]: catalogue_sink})
        self.assertEqual(pg.call_args_list[-2].args, ("personal", "dbt", "pdkp_airflow_conformance_personal"))
        pg.assert_called_with("personal", "index_control", reconcile.CONTROL_DB)
        quality, receipt = invoke.call_args_list[-2:]
        self.assertEqual(quality.args[2]["attempt"], 2)
        self.assertEqual(receipt.args[1], "pdkp_knowledge.scan_receipt")
        self.assertEqual(receipt.args[2]["load_ids"], ["1234.5"])
        sink.add.assert_called_once()
        catalogue_sink.add.assert_called_once()
        self.assertEqual(sink.add.call_args.kwargs["extra"]["load_ids"], ["1234.5"])
        self.assertTrue(sink.add.call_args.args[0].uri.endswith("personal/pdkp_models/paperless_current_routes"))

    def test_index_maps_a_depth_first_delivery_after_revocations(self):
        for domain in ("home", "personal"):
            dag = reconcile.make_index_dag(domain)
            self.assertEqual(dag.dag_id, f"pdkp.{domain}.index_paperless")
            self.assertTrue(dag.is_paused_upon_creation)
            tasks = ["prepare_index", "deliver.stage", "deliver.quality", "deliver.publish"]
            self.assertEqual(set(dag.task_ids), set(tasks))
            self.assertEqual(dag.get_task("prepare_index").downstream_task_ids, set(tasks[1:]))
            self.assertEqual(dag.get_task("deliver.stage").downstream_task_ids, {"deliver.quality"})
            self.assertEqual(dag.get_task("deliver.quality").downstream_task_ids, {"deliver.publish"})
            self.assertGreater(dag.get_task("deliver.stage").execution_timeout, timedelta(hours=3))
            self.assertGreater(dag.dagrun_timeout, dag.get_task("deliver.stage").execution_timeout)
            self.assertEqual(dag.get_task("deliver.quality").execution_timeout, timedelta(minutes=10))
            for task in dag.tasks:
                self.assertEqual(task.pool, f"pdkp_{domain}_index")
                self.assertIs(task._pre_execute_hook, reconcile.assert_resources_ready)
            self.assertFalse(dag.get_task("deliver.publish").do_xcom_push)

    def test_only_a_new_index_publication_emits_the_opaque_batch_receipt(self):
        dag = reconcile.make_index_dag("home")
        task = dag.get_task("deliver.publish")
        target = reconcile.DOMAIN_TARGETS["home"]
        routes = Asset(f"{reconcile.postgres_namespace(target)}/pdkp_models/paperless_current_routes")
        event = route_event(self.home.dag_id, ["scan-1"], datetime.now(UTC))
        context = {"run_id": "asset-run", "triggering_asset_events": {routes: [event]}}
        settings = ({}, Path(sys.executable), self.state, self.state, {})
        receipt = {"batch_id": str(uuid4()), "load_id": "123.4"}
        sink = Mock()
        outlets = defaultdict(lambda: sink)
        with (patch.object(reconcile, "get_current_context", return_value=context),
              patch.object(reconcile, "settings", return_value=settings),
              patch.object(reconcile, "paperless_reader", return_value={}),
              patch.object(reconcile, "private_json", return_value={"page_policy": {}}),
              patch.object(reconcile, "postgres", return_value={}),
              patch.object(reconcile, "run_module", return_value={"batch_id": receipt["batch_id"], "already_active": True})
              as run):
            task.python_callable("mapped", receipt, outlet_events=outlets)
            sink.add.assert_not_called()
            run.return_value["already_active"] = False
            task.python_callable("mapped", receipt, outlet_events=outlets)
        events = {".".join(call.args[0].uri.rsplit("/", 2)[-2:]): call.kwargs["extra"]
                  for call in sink.add.call_args_list}
        self.assertEqual(events, {"ingestion.index_publications": {"published": 1, "batch_id": receipt["batch_id"],
                                                                 "candidate_load_id": receipt["load_id"]},
                                  "documents.sources": {"published": 1}, "public.document_routes": {"published": 1}})

    def test_stage_logs_only_structured_progress_from_the_private_worker(self):
        scripts = self.state / "scripts"
        scripts.mkdir()
        (scripts / "fixture_progress.py").write_text(
            'import sys\nprint("private fixture stderr", file=sys.stderr)\n'
            'print("PDKP_INDEX_PROGRESS extract 8 144 6", file=sys.stderr)\n'
            'print(\'{"verified":true}\')\n'
        )
        with patch.object(reconcile, "ROOT", self.state), self.assertLogs(reconcile.LOG, level="INFO") as captured:
            result = reconcile.run_module(Path(sys.executable), "fixture_progress", {}, stage_timeout=10)
        self.assertEqual(result, {"verified": True})
        self.assertEqual(len(captured.output), 1)
        self.assertIn("extract: 8/144 windows, 6 recovered", captured.output[0])

    def test_only_latest_verified_event_of_the_same_domain_is_used(self):
        uri = "postgres://example/home/models/routes"
        upstream = "pdkp.home.reconcile_paperless"
        now = datetime.now(UTC)
        latest = route_event(upstream, ["new.1"], now, event_id=2)
        earlier = route_event(upstream, ["old.1"], now, event_id=1)
        unrelated = route_event("pdkp.personal.reconcile_paperless", ["other.1"], now + timedelta(seconds=1))
        context = {"triggering_asset_events": {Asset(uri): [earlier, latest, unrelated]}}
        self.assertEqual(reconcile.triggering_loads(context, Asset(uri), upstream), ["new.1"])
        with self.assertRaises(AirflowSkipException):
            reconcile.triggering_loads({}, Asset(uri), upstream)
        with self.assertRaises(AirflowSkipException):
            reconcile.triggering_loads(context, Asset("postgres://example/personal/models/routes"), upstream)
        latest.extra["load_ids"] = ["invalid load"]
        with self.assertRaises(AirflowFailException):
            reconcile.triggering_loads(context, Asset(uri), upstream)
