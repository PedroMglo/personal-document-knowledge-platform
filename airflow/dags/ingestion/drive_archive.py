"""Inventory the approved Drive folder, then reconcile its archive in Paperless."""

import json
import logging
import os
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from airflow.providers.openlineage.api import emit_dataset_lineage
from airflow.sdk import Asset, AssetAlias, Connection, Variable, dag, task
from airflow.sdk.exceptions import AirflowFailException
from openlineage.client.event_v2 import Dataset
from pdkp_airflow.deployment import Deployment, postgres_namespace
from resource_gate import assert_resources_ready

LOG = logging.getLogger(__name__)
DAG_ID = "pdkp.documents.drive_archive"
POOL = "pdkp_intake"
ROOT = Path(__file__).resolve().parents[2]
DEPLOYMENT = Deployment(ROOT)
RAW_TARGET = DEPLOYMENT.postgres_target("pdkp_postgres_raw")
if RAW_TARGET != DEPLOYMENT.postgres_target("pdkp_postgres_archive"):
    raise AirflowFailException("PDKP Drive inventory and publication must use the same PostgreSQL database")
DB_NAMESPACE = postgres_namespace(RAW_TARGET)
DRIVE_NAMESPACE = f"gdrive://pdkp-{DEPLOYMENT.environment}"
PAPERLESS_NAMESPACE = DEPLOYMENT.paperless_namespace()
DRIVE_FOLDER = Asset(f"{DRIVE_NAMESPACE}/approved-root")
RAW_INVENTORY = Asset(f"{DB_NAMESPACE}/pdkp_raw/drive_inventory")
PUBLICATIONS = Asset(f"{DB_NAMESPACE}/pdkp_archive/drive_publications")
PAPERLESS = Asset(f"{PAPERLESS_NAMESPACE}/api/documents")
DRIVE_LINEAGE = Dataset(namespace=DRIVE_NAMESPACE, name="approved-root")
PAPERLESS_LINEAGE = Dataset(namespace=PAPERLESS_NAMESPACE, name="api/documents")
INVENTORY_OUTPUT = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-drive-inventory")
ARCHIVE_OUTPUT = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-drive-archive")


def settings():
    profile, _ = DEPLOYMENT.runtime(Variable.get, "pdkp_intake_activation", "drive_archive_enabled")
    state = DEPLOYMENT.path("pdkp_intake_state")
    if not state.is_dir():
        raise AirflowFailException("PDKP state volume is unavailable")
    proxies = {
        "oauth": DEPLOYMENT.https_proxy("pdkp_drive_oauth", "oauth2.googleapis.com"),
        "api": DEPLOYMENT.https_proxy("pdkp_drive_api", "www.googleapis.com"),
    }
    intake = DEPLOYMENT.private_json(DEPLOYMENT.path("pdkp_intake_secrets") / "intake.json")
    intake["drive_proxies"] = proxies
    python = Path(profile.get("dlt_python", ""))
    if not python.is_absolute() or not python.is_file():
        raise AirflowFailException("PDKP dlt runtime is unavailable")
    return python, state, intake


def postgres(connection_id: str) -> tuple[dict, dict]:
    connection = DEPLOYMENT.postgres(connection_id, Connection.get)
    fields = {name: connection[name] for name in ("host", "port", "password")}
    return connection, {**fields, "dbname": connection["database"], "user": connection["username"], **connection["query"]}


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
    doc_md="""The manager must verify the runtime, connections, egress,
    pool, state and credential volumes before activation. Paperless tasks already
    submitted are reconciled on the next run. Receipts and committed inventory
    are the only data emitted as updates. Document contents and credentials are
    passed neither through XCom nor through the logs.
    """,
)
def drive_archive():
    @task(inlets=[DRIVE_FOLDER], outlets=[INVENTORY_OUTPUT], do_xcom_push=False)
    def inventory(*, outlet_events):
        python, state, intake = settings()
        working_dir = state / "inventory"
        working_dir.mkdir(mode=0o700, exist_ok=True)
        credentials, _ = postgres("pdkp_postgres_raw")
        result, report = execute(ROOT, python, "pipelines.drive_inventory", {
            "folder_id": intake["drive"]["folder_id"], "oauth": intake["drive"]["oauth"],
            "credentials": credentials, "state_dir": str(working_dir), "proxies": intake["drive_proxies"],
        })
        load_ids = report.get("load_ids")
        if result or not isinstance(load_ids, list) or type(report.get("inventory_loaded")) is not bool:
            raise RuntimeError("PDKP Drive inventory did not complete successfully")
        if report["inventory_loaded"]:
            outlet_events[INVENTORY_OUTPUT].add(RAW_INVENTORY, extra={"load_packages": len(load_ids)})
        emit_dataset_lineage(inputs=[DRIVE_LINEAGE])
        LOG.info("PDKP inventory: %d completed load packages", len(load_ids))

    @task(inlets=[DRIVE_FOLDER, RAW_INVENTORY], outlets=[ARCHIVE_OUTPUT], do_xcom_push=False)
    def publish(*, outlet_events):
        python, state, intake = settings()
        staging = state / "staging"
        staging.mkdir(mode=0o700, exist_ok=True)
        _, credentials = postgres("pdkp_postgres_archive")
        config = intake["archive"]
        reader = DEPLOYMENT.verify_paperless(config["paperless"])
        result, report = execute(ROOT, python, "pdkp_intake.publish_drive", {
            "folder_id": intake["drive"]["folder_id"], "oauth": intake["drive"]["oauth"],
            "proxies": intake["drive_proxies"],
            "database": credentials, "paperless": reader, "policy": config["policy"],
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
        emit_dataset_lineage(inputs=[DRIVE_LINEAGE], outputs=[PAPERLESS_LINEAGE] if counts["archived"] else None)

    inventory() >> publish()


drive_archive()
