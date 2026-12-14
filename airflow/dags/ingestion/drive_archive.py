"""Inventory the approved Drive folder, then reconcile its archive in Paperless."""

import json
import logging
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from airflow.sdk import Asset, AssetAlias, Connection, Variable, dag, task
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from resource_gate import assert_resources_ready

LOG = logging.getLogger(__name__)
DAG_ID = "pdkp.documents.drive_archive"
POOL = "pdkp_intake"
DATABASE = "pdkp_airflow_conformance"
DRIVE_FOLDER = Asset("gdrive://pdkp-conformance/approved-root")
RAW_INVENTORY = Asset(f"postgres://postgres:5432/{DATABASE}/pdkp_raw/drive_inventory")
PUBLICATIONS = Asset(f"postgres://postgres:5432/{DATABASE}/pdkp_archive/drive_publications")
PAPERLESS = Asset("http://pdkp-paperless-conformance:8000/api/documents/")
INVENTORY_OUTPUT = AssetAlias("pdkp-conformance-drive-inventory")
ARCHIVE_OUTPUT = AssetAlias("pdkp-conformance-drive-archive")
POSTGRES_OPTIONS = {"sslmode", "sslrootcert", "sslcert", "sslkey", "sslcrl", "application_name",
                    "connect_timeout", "keepalives_idle", "client_encoding"}


def access_path(root: Path, identifier: str) -> Path:
    request = root / "contracts" / "access" / f"{identifier}.yml"
    return Path(yaml.safe_load(request.read_text())["access"]["mount_path"])


def settings(root: Path):
    profile = Variable.get("pdkp_runtime", default=None, deserialize_json=True)
    if profile is not None and not isinstance(profile, dict):
        raise AirflowFailException("PDKP runtime profile must be an object")
    if profile is None or profile.get("drive_archive_enabled") is not True:
        raise AirflowSkipException("PDKP archive activation is pending")
    manifest = yaml.safe_load((root / "project.yml").read_text())
    if profile.get("environment") != manifest["environment"] or manifest["environment"] != "conformance":
        raise AirflowFailException("PDKP runtime environment does not match the reviewed conformance bundle")

    state = access_path(root, "pdkp_intake_state")
    if not state.is_dir():
        raise AirflowFailException("PDKP state volume is unavailable")
    config = access_path(root, "pdkp_intake_secrets") / "intake.json"
    try:
        intake = json.loads(config.read_text())
    except (OSError, ValueError):
        raise AirflowFailException("PDKP intake credentials are unavailable") from None
    if not isinstance(intake, dict) or intake.get("environment") != profile["environment"]:
        raise AirflowFailException("PDKP intake credentials belong to another environment")
    python = Path(profile["dlt_python"])
    if not python.is_absolute() or not python.is_file():
        raise AirflowFailException("PDKP dlt runtime is unavailable")
    return python, state, intake


def postgres(connection_id: str) -> tuple[dict, dict]:
    connection = Connection.get(connection_id)
    tls = connection.extra_dejson
    if (not set(tls) <= POSTGRES_OPTIONS
            or (connection.conn_type, connection.host, connection.port, connection.schema, tls.get("sslmode"))
            != ("postgres", "postgres", 5432, DATABASE, "verify-full")):
        raise AirflowFailException("PDKP PostgreSQL Connection does not match the reviewed target")
    fields = {"host": connection.host, "port": connection.port, "password": connection.password}
    return ({**fields, "database": connection.schema, "username": connection.login, "query": tls},
            {**fields, "dbname": connection.schema, "user": connection.login, **tls})


def execute(root: Path, python: Path, module: str, payload: dict) -> tuple[int, dict]:
    environment = {
        "PATH": os.defpath,
        "LANG": "C.UTF-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONPATH": os.pathsep.join(str(root / directory) for directory in ("dlt", "scripts")),
        "DLT_PROJECT_DIR": str(root / "dlt"),
        "DLT_USE_JSON": "simplejson",
    }
    try:
        process = subprocess.run([python, "-B", "-m", module], cwd=root / "dlt", env=environment,
                                 input=json.dumps(payload), text=True, capture_output=True, timeout=540,
                                 check=False)
        report = json.loads(process.stdout)
        if not isinstance(report, dict):
            raise ValueError()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise RuntimeError("PDKP task did not return a valid result") from None
    return process.returncode, report


@dag(
    dag_id=DAG_ID,
    schedule="0 * * * *",
    start_date=datetime(2026, 12, 14, tzinfo=UTC),
    catchup=False,
    is_paused_upon_creation=True,
    max_active_runs=1,
    max_active_tasks=1,
    dagrun_timeout=timedelta(minutes=40),
    default_args={"owner": "PedroMglo", "pool": POOL, "pre_execute": assert_resources_ready,
                  "retries": 1, "retry_delay": timedelta(minutes=2), "execution_timeout": timedelta(minutes=10)},
    tags=["project:pdkp", "domain:documents", "type:ingestion", "criticality:medium"],
    description="Inventory and archive the configured Drive tree in the approved Paperless instance.",
    doc_md="""Conformance bundle. The manager must verify the runtime, connections, egress,
    pool, state and credential volumes before activation. Paperless tasks already
    submitted are reconciled on the next run. Receipts and committed inventory
    are the only data emitted as updates. Document contents and credentials are
    passed neither through XCom nor through the logs.
    """,
)
def drive_archive():
    @task(inlets=[DRIVE_FOLDER], outlets=[INVENTORY_OUTPUT], do_xcom_push=False)
    def inventory(*, outlet_events):
        root = Path(__file__).resolve().parents[2]
        python, state, intake = settings(root)
        working_dir = state / "inventory"
        working_dir.mkdir(mode=0o700, exist_ok=True)
        credentials, _ = postgres("pdkp_postgres_raw")
        result, report = execute(root, python, "pipelines.drive_inventory", {
            "folder_id": intake["drive"]["folder_id"], "oauth": intake["drive"]["oauth"],
            "credentials": credentials, "state_dir": str(working_dir),
        })
        load_ids = report.get("load_ids")
        if result or not isinstance(load_ids, list) or type(report.get("inventory_loaded")) is not bool:
            raise RuntimeError("PDKP Drive inventory did not complete successfully")
        if report["inventory_loaded"]:
            outlet_events[INVENTORY_OUTPUT].add(RAW_INVENTORY, extra={"load_packages": len(load_ids)})
        LOG.info("PDKP inventory: %d completed load packages", len(load_ids))

    @task(inlets=[DRIVE_FOLDER, RAW_INVENTORY], outlets=[ARCHIVE_OUTPUT], do_xcom_push=False)
    def publish(*, outlet_events):
        root = Path(__file__).resolve().parents[2]
        python, state, intake = settings(root)
        staging = state / "staging"
        staging.mkdir(mode=0o700, exist_ok=True)
        _, credentials = postgres("pdkp_postgres_archive")
        config = intake["archive"]
        endpoint = urlsplit(config["paperless"]["base"])
        if (endpoint.scheme, endpoint.netloc, endpoint.path.rstrip("/"), endpoint.query, endpoint.fragment) != (
            "http", "pdkp-paperless-conformance:8000", "", "", ""
        ):
            raise AirflowFailException("PDKP Paperless endpoint does not match the reviewed target")
        result, report = execute(root, python, "pdkp_intake.publish_drive", {
            "folder_id": intake["drive"]["folder_id"], "oauth": intake["drive"]["oauth"],
            "database": credentials, "paperless": config["paperless"], "policy": config["policy"],
            "staging_dir": str(staging), "max_bytes": config["max_bytes"],
        })
        fields = ("archived", "same_content", "submitted", "pending", "restricted", "unsupported",
                  "unconfirmed", "needs_review")
        counts = {field: report.get(field, 0) for field in fields}
        if any(type(value) is not int or value < 0 for value in counts.values()):
            raise AirflowFailException("PDKP Paperless publisher returned invalid counts")
        LOG.info("PDKP publication: %s", counts)
        if result or counts["unconfirmed"] or counts["needs_review"]:
            raise RuntimeError("PDKP Paperless publication requires reconciliation")
        if counts["archived"]:
            outlet_events[ARCHIVE_OUTPUT].add(PAPERLESS, extra={"archived": counts["archived"]})
        if counts["archived"] or counts["same_content"]:
            outlet_events[ARCHIVE_OUTPUT].add(PUBLICATIONS, extra={"receipts": counts["archived"] + counts["same_content"]})

    inventory() >> publish()


drive_archive()
