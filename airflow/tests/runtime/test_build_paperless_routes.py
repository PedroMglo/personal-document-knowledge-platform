import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pdkp_knowledge.build_routes import REQUIRED_DBT_RESULTS, build

POLICY = {"domain_id": "home", "database": "pdkp_airflow_conformance_home", "route_revision": 1,
          "processing_profile": "paperless-archive-pages-ai-v1", "sensitivity": "technical", "allow_restricted": False,
          "route": {"require_all_tags": ["Casa"], "deny_any_tags": ["Rever/Indexacao"],
                    "approved_owner_ids": [1], "approval_tag": "Indexacao/Aprovada"}}
CONNECTION = {"database": POLICY["database"], "host": "postgres", "port": 5432, "username": "dbt_fixture",
              "password": "synthetic-secret", "query": {"sslmode": "verify-full", "sslrootcert": "/fixture/ca"}}


class BuildPaperlessRoutesTest(unittest.TestCase):
    def setUp(self):
        self.working_dir = TemporaryDirectory()
        self.addCleanup(self.working_dir.cleanup)
        self.options = {"binary": "/bin/true", "project_dir": "/fixture/dbt", "artifacts_dir": self.working_dir.name,
                        "attempt": 1, "database": CONNECTION, "policy": POLICY, "load_ids": ["1234.5"]}

    def fake_run(self, command, *, env, **kwargs):
        profiles = Path(command[command.index("--profiles-dir") + 1])
        text = (profiles / "profiles.yml").read_text()
        self.assertNotIn(CONNECTION["password"], text)
        self.assertIn("DBT_ENV_SECRET_PDKP_PASSWORD", text)
        self.assertEqual(env["DBT_ENV_SECRET_PDKP_PASSWORD"], CONNECTION["password"])
        variables = json.loads(command[command.index("--vars") + 1])
        self.assertEqual(variables["pdkp_expected_domain"], "home")
        self.assertEqual(variables["pdkp_expected_revision"], 1)
        self.assertEqual(len(variables["pdkp_expected_policy"]), 64)
        self.assertEqual(variables["pdkp_expected_loads"], ["1234.5"])
        target = Path(command[command.index("--target-path") + 1])
        target.mkdir()
        (target / "run_results.json").write_text(json.dumps({"results": self.results}))

    def test_native_results_are_preserved_and_profile_is_temporary(self):
        self.results = [{"unique_id": name, "status": result} for name, result in REQUIRED_DBT_RESULTS.items()]
        with patch("pdkp_knowledge.build_routes.subprocess.run", side_effect=self.fake_run):
            self.assertEqual(build(**self.options), {"validated": True, "tests_passed": 3})
        self.assertEqual(len(list(Path(self.working_dir.name).glob("*/target/run_results.json"))), 1)
        self.assertEqual(list(Path(self.working_dir.name).rglob("profiles.yml")), [])

    def test_successful_command_without_required_scope_test_is_not_success(self):
        self.results = [{"unique_id": "model.pdkp.paperless_current_routes", "status": "success"}]
        with patch("pdkp_knowledge.build_routes.subprocess.run", side_effect=self.fake_run):
            with self.assertRaisesRegex(ValueError, "mandatory data tests"):
                build(**self.options)

    def test_missing_or_unrecognized_load_identity_never_runs_dbt(self):
        with patch("pdkp_knowledge.build_routes.subprocess.run") as runner:
            for value in ([], ["not a load ID'"], [41]):
                with self.assertRaisesRegex(ValueError, "committed dlt load IDs"):
                    build(**{**self.options, "load_ids": value})
            runner.assert_not_called()
