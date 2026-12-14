import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import yaml
from airflow.sdk.exceptions import AirflowFailException
from pdkp_airflow import deployment

ROOT = Path(__file__).resolve().parents[2]


class DeploymentBindingTest(unittest.TestCase):
    def test_production_uses_the_effective_connection_and_worker_runtime(self):
        request = yaml.safe_load((ROOT / "contracts/connections/pdkp_home_inventory.yml").read_text())
        effective = {**request["connection"], "host": "db-production.internal", "port": 5432,
                     "schema": "pdkp_home_production",
                     "login": "pdkp_home_production_inventory"}
        project = {"environment": "production", "runtime_id": "pdkp-py312-v1", "resource_envelopes": [{
            "kind": "connection", "id": "pdkp_home_inventory", "project_id": "pdkp", "environment": "production",
            "request": request, "bindings": {"connection": effective},
        }]}
        with patch.object(deployment, "project_for", return_value=project):
            binding = deployment.Deployment(ROOT)
        target = binding.postgres_target("pdkp_home_inventory")
        self.assertEqual(deployment.postgres_namespace(target), "postgres://db-production.internal:5432/pdkp_home_production")

        def connection(config):
            return SimpleNamespace(**{key: config[key] for key in deployment.CONNECTION_FIELDS},
                                   password="synthetic", extra_dejson=config["extra"])

        with self.assertRaises(AirflowFailException):
            binding.postgres("pdkp_home_inventory", Mock(return_value=connection(request["connection"])))
        self.assertEqual(binding.postgres("pdkp_home_inventory", Mock(return_value=connection(effective)))["database"],
                         "pdkp_home_production")
        runtime = {"dlt_python": "/reviewed/python", "runtime_id": project["runtime_id"], "environment": "production"}
        activation = {"environment": "production", "drive_archive_enabled": True, "dlt_python": "/untrusted/python"}
        profile = {"pdkp_runtime": runtime, "pdkp_intake_activation": activation}

        def variable(name, **kwargs):
            return profile[name]

        with patch.dict(deployment.os.environ, {"AIRFLOW_MANAGEMENT_ENVIRONMENT": "dev"}):
            with self.assertRaises(AirflowFailException):
                binding.runtime(variable, "pdkp_intake_activation", "drive_archive_enabled")
        with patch.dict(deployment.os.environ, {"AIRFLOW_MANAGEMENT_ENVIRONMENT": "prd"}):
            approved, _ = binding.runtime(variable, "pdkp_intake_activation", "drive_archive_enabled")
            self.assertEqual(approved["dlt_python"], "/reviewed/python")
            activation["environment"] = "development"
            with self.assertRaises(AirflowFailException):
                binding.runtime(variable, "pdkp_intake_activation", "drive_archive_enabled")

        project["resource_envelopes"][0]["environment"] = "development"
        with patch.object(deployment, "project_for", return_value=project):
            with self.assertRaises(AirflowFailException):
                deployment.Deployment(ROOT)
