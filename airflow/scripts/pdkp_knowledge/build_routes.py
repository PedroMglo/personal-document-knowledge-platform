"""Run the approved native dbt binary and verify the Paperless quality gates."""

import json
import os
import re
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp

import psycopg2
import yaml
from psycopg2.extras import RealDictCursor
from sources.pdkp_paperless_inventory import source_scope

from .paperless_pages import ScanSuperseded
from .verified_scan import current_scan

REQUIRED_DBT_RESULTS = {
    "model.pdkp.paperless_current_scan": "success",
    "model.pdkp.paperless_current_routes": "success",
    "test.pdkp.paperless_scan_reconciles": "pass",
    "test.pdkp.paperless_route_evidence": "pass",
    "test.pdkp.paperless_scan_expected_scope": "pass",
}
INDEX_REQUIRED_DBT_RESULTS = {
    "model.pdkp.paperless_index_deliveries": "success",
    "model.pdkp.paperless_index_chunks": "success",
    "model.pdkp.paperless_index_documentary_records": "success",
    "test.pdkp.paperless_index_delivery_verified": "pass",
}
SSL_OPTIONS = {"sslmode", "sslrootcert", "sslcert", "sslkey", "connect_timeout"}
LOAD_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
DELIVERY_KEY = re.compile(r"[a-f0-9]{64}")


def check_index_scan(database, scope, load_ids):
    tls = {name: value for name, value in database["query"].items() if name in SSL_OPTIONS}
    with closing(psycopg2.connect(host=database["host"], port=database["port"], dbname=scope.database,
                                  user=database["username"], password=database["password"], **tls)) as conn:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            current_scan(cursor, scope, load_ids)


def build(*, binary: str, project_dir: str, artifacts_dir: str, attempt: int, database: dict, policy: dict,
          load_ids: list[str], index_receipts: list[dict] | None = None):
    scope = source_scope(policy)
    if not isinstance(load_ids, list) or not load_ids or any(
        not isinstance(value, str) or not LOAD_ID.fullmatch(value) for value in load_ids
    ):
        raise ValueError("PDKP dbt needs the Airflow run's committed dlt load IDs")
    if scope.database != database["database"] or database["query"].get("sslmode") != "verify-full":
        raise ValueError("PDKP dbt needs the approved domain connection with authenticated TLS")
    parent = Path(artifacts_dir)
    executable = Path(binary)
    if (not parent.is_absolute() or not parent.is_dir() or not executable.is_absolute()
            or not executable.is_file() or type(attempt) is not int or attempt < 1):
        raise ValueError("PDKP dbt needs a provisioned artifact location and native runtime")
    artifact = Path(mkdtemp(prefix=f"attempt-{attempt}-", dir=parent))
    target = artifact / "target"
    profile = {"type": "postgres", "host": database["host"], "port": database["port"],
               "user": database["username"], "dbname": scope.database, "schema": "pdkp_models", "threads": 1,
               "password": "{{ env_var('DBT_ENV_SECRET_PDKP_PASSWORD') }}",
               **{name: value for name, value in database["query"].items() if name in SSL_OPTIONS}}
    variables = {"pdkp_expected_domain": scope.domain_id, "pdkp_expected_policy": scope.policy_hash,
                 "pdkp_expected_revision": scope.route_revision, "pdkp_expected_loads": load_ids}
    selection = ["--exclude", "tag:pdkp_index"]
    required = REQUIRED_DBT_RESULTS
    if index_receipts is not None:
        if not isinstance(index_receipts, list) or not index_receipts or any(
            not isinstance(row, dict) or not isinstance(row.get("delivery_key"), str)
            or not DELIVERY_KEY.fullmatch(row["delivery_key"])
            or not isinstance(row.get("load_id"), str) or not LOAD_ID.fullmatch(row["load_id"])
            for row in index_receipts
        ):
            raise ValueError("PDKP dbt needs complete index delivery identities")
        variables["pdkp_expected_index_receipts"] = [
            {"delivery_key": row["delivery_key"], "load_id": row["load_id"]} for row in index_receipts
        ]
        selection = ["--select", "tag:pdkp_index"]
        required = INDEX_REQUIRED_DBT_RESULTS
        check_index_scan(database, scope, load_ids)
    environment = {"PATH": os.defpath, "LANG": "C.UTF-8", "HOME": str(artifact), "PYTHONNOUSERSITE": "1",
                   "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
                   "DBT_ENV_SECRET_PDKP_PASSWORD": database["password"] or ""}
    with TemporaryDirectory(prefix="profiles-", dir=artifact) as directory:
        config = {"pdkp": {"target": "domain", "outputs": {"domain": profile}}}
        (Path(directory) / "profiles.yml").write_text(yaml.safe_dump(config))
        with (artifact / "dbt-output.log").open("w") as log:
            try:
                subprocess.run([executable, "build", "--project-dir", project_dir, "--profiles-dir", directory,
                                "--target-path", target, "--log-path", artifact / "logs", "--vars", json.dumps(variables),
                                *selection],
                               env=environment, stdout=log, stderr=subprocess.STDOUT, check=True, timeout=480)
            except subprocess.CalledProcessError:
                result_file = target / "run_results.json"
                if index_receipts is not None and result_file.is_file():
                    failed = {row["unique_id"]: row["status"] for row in json.loads(result_file.read_text())["results"]
                              if row["status"] not in {"success", "pass"}}
                    if failed == {"test.pdkp.paperless_index_delivery_verified": "fail"}:
                        check_index_scan(database, scope, load_ids)
                raise
    results = json.loads((target / "run_results.json").read_text())["results"]
    statuses = {row["unique_id"]: row["status"] for row in results}
    if any(statuses.get(name) != expected for name, expected in required.items()):
        raise ValueError("PDKP dbt model and mandatory data tests require successful native results")
    return {"validated": True, "tests_passed": sum(value == "pass" for value in statuses.values())}


if __name__ == "__main__":
    try:
        result = build(**json.load(sys.stdin))
    except ScanSuperseded:
        result = {"scan_superseded": True}
    except Exception as error:
        print(f"Paperless route validation failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))
