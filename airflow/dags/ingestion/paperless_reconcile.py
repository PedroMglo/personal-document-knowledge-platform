"""Observe and validate one Paperless knowledge domain at a time."""

import hashlib
import json
import logging
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from select import select
from threading import Event, Thread
from uuid import UUID

from airflow.providers.openlineage.api import emit_dataset_lineage
from airflow.sdk import Asset, AssetAlias, Connection, Variable, dag, get_current_context, task, task_group
from airflow.sdk.exceptions import AirflowFailException, AirflowSkipException
from openlineage.client.event_v2 import Dataset
from pdkp_airflow.deployment import Deployment, postgres_namespace
from resource_gate import assert_resources_ready

LOG = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parents[2]
DEPLOYMENT = Deployment(ROOT)
LOAD_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
WORK_REFERENCE = re.compile(r"[0-9a-f]{32}")
INDEX_MODULE = "pdkp_knowledge.index_workflow"
MAX_INDEX_STAGE_SECONDS = 10800
INDEX_PROGRESS = re.compile(r"PDKP_INDEX_PROGRESS (extract|embed) ([0-9]{1,6}) ([0-9]{1,6}) ([0-9]{1,6})")
DOMAIN_TARGETS = {domain: DEPLOYMENT.postgres_target(f"pdkp_{domain}_inventory") for domain in ("home", "personal")}
CONTROL_TARGET = DEPLOYMENT.postgres_target("pdkp_home_index_control")
CONTROL_DB = CONTROL_TARGET[2]
CONTROL_NAMESPACE = postgres_namespace(CONTROL_TARGET)
PAPERLESS_NAMESPACE = DEPLOYMENT.paperless_namespace()
PAPERLESS_LINEAGE = Dataset(namespace=PAPERLESS_NAMESPACE, name="api/documents")
if (len({*DOMAIN_TARGETS.values(), CONTROL_TARGET}) != 3
        or CONTROL_TARGET != DEPLOYMENT.postgres_target("pdkp_personal_index_control")
        or any(DEPLOYMENT.postgres_target(f"pdkp_{domain}_{role}") != target
               for domain, target in DOMAIN_TARGETS.items() for role in ("dbt", "index_writer", "activate"))):
    raise AirflowFailException("PDKP requires one catalogue and separate, consistently bound domain databases")


def access_path(domain: str, resource: str) -> Path:
    return DEPLOYMENT.path(f"pdkp_{domain}_{resource}")


def private_json(folder: Path, filename: str) -> dict:
    return DEPLOYMENT.private_json(folder / filename)


def settings(domain: str, database: str, *, index=False):
    enabled = "paperless_index_enabled" if index else "paperless_reconcile_enabled"
    profile, workload = DEPLOYMENT.runtime(Variable.get, f"pdkp_{domain}_runtime", enabled)
    state = access_path(domain, "index_state" if index else "reconcile_state")
    python = Path(profile.get("dlt_python", ""))
    if not state.is_dir() or not python.is_absolute() or not python.is_file():
        raise AirflowFailException("PDKP domain state or dlt runtime is unavailable")
    private = access_path(domain, "reconcile_secrets")
    policy = private_json(private, "policy.json").get("policy")
    # The registered catalogue policy decides which sensitivity personal uses.
    allowed_sensitivities = {"home": ("technical",), "personal": ("technical", "restricted")}.get(domain, ())
    if (not isinstance(policy, dict) or policy.get("domain_id") != domain or policy.get("database") != database
            or policy.get("sensitivity") not in allowed_sensitivities):
        raise AirflowFailException("PDKP routing policy does not match the reviewed domain")
    if index:
        profile = {**profile, "max_index_documents": workload["max_index_documents"],
                   "gpu_relay_uid": workload["gpu_relay_uid"]}
    return profile, python, state, private, policy


def paperless_reader(private: Path) -> dict:
    return DEPLOYMENT.verify_paperless(private_json(private, "reader.json")["paperless"])


def postgres(domain: str, role: str, database: str) -> dict:
    connection = DEPLOYMENT.postgres(f"pdkp_{domain}_{role}", Connection.get)
    if connection["database"] != database:
        raise AirflowFailException("PDKP PostgreSQL Connection does not match the reviewed domain and role")
    return connection


def log_index_progress(fd, finished):
    pending = b""
    while True:
        readable, _, _ = select([fd], [], [], 0.2)
        if not readable:
            if finished.is_set():
                return
            continue
        data = os.read(fd, 4096)
        if not data:
            return
        *lines, pending = (pending + data).split(b"\n")
        pending = pending[-128:]
        for line in lines:
            match = INDEX_PROGRESS.fullmatch(line.decode("ascii", errors="replace"))
            if match:
                phase, done, total, reused = match.groups()
                LOG.info("PDKP index %s: %s/%s windows, %s recovered", phase, done, total, reused)
        if finished.is_set():
            return


def run_module(python: Path, module: str, payload: dict, *, stage_timeout: int | None = None) -> dict:
    environment = {"PATH": os.defpath, "LANG": "C.UTF-8", "PYTHONNOUSERSITE": "1",
                   "PYTHONPATH": os.pathsep.join(str(ROOT / directory) for directory in ("dlt", "scripts")),
                   "DLT_PROJECT_DIR": str(ROOT / "dlt"), "DLT_USE_JSON": "simplejson"}
    try:
        command = [python, "-B", "-m", module]
        if stage_timeout is None:
            task = subprocess.run(command, cwd=ROOT, env=environment, input=json.dumps(payload), text=True,
                                  capture_output=True, timeout=540, check=False)
            output = task.stdout
        else:
            read_fd, write_fd = os.pipe()
            with os.fdopen(read_fd) as logs, os.fdopen(write_fd, "w") as errors, subprocess.Popen(
                command, cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True,
            ) as task:
                errors.close()
                finished = Event()
                worker = Thread(target=log_index_progress, args=(logs.fileno(), finished), daemon=True)
                worker.start()
                try:
                    output, _ = task.communicate(json.dumps(payload), timeout=stage_timeout)
                except BaseException:
                    task.kill()
                    raise
                finally:
                    finished.set()
                    worker.join(timeout=1)
        if task.returncode:
            raise RuntimeError(f"PDKP domain task failed ({module}, exit {task.returncode})")
        report = json.loads(output)
        if not isinstance(report, dict):
            raise ValueError()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise RuntimeError(f"PDKP domain task did not return valid results ({module})") from None
    if report == {"scan_superseded": True}:
        raise AirflowSkipException("A newer Paperless scan superseded this task's inventory")
    return report


def make_domain_dag(domain: str):
    database = DOMAIN_TARGETS[domain][2]
    pg = postgres_namespace(DOMAIN_TARGETS[domain])
    source = Asset(f"{PAPERLESS_NAMESPACE}/{domain}")
    registered_sources = Asset(f"{pg}/documents/sources")
    registered_routes = Asset(f"{CONTROL_NAMESPACE}/public/document_routes")
    observations = {table: Asset(f"{pg}/pdkp_raw/{table}") for table in ("paperless_scans", "paperless_sources")}
    routes = Asset(f"{pg}/pdkp_models/paperless_current_routes")
    catalogue = Asset(f"{CONTROL_NAMESPACE}/public/domains")
    raw_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-paperless-inventory")
    validated_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-paperless-routes")
    catalogue_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-paperless-scan-receipt")

    @dag(
        dag_id=f"pdkp.{domain}.reconcile_paperless", schedule="*/15 * * * *",
        start_date=datetime(2026, 12, 14, tzinfo=UTC), catchup=False, is_paused_upon_creation=True,
        max_active_runs=1, max_active_tasks=1, dagrun_timeout=timedelta(minutes=30),
        default_args={"owner": "PedroMglo", "pool": f"pdkp_{domain}_reconcile", "pre_execute": assert_resources_ready,
                      "retries": 1, "retry_delay": timedelta(minutes=2), "execution_timeout": timedelta(minutes=10)},
        tags=["project:pdkp", f"domain:{domain}", "type:ingestion", "criticality:medium"],
        description=f"Observe Paperless and validate Knowledge routes for the {domain} domain.",
        doc_md="""Only a manager-authorized domain may run. A complete scoped
        observation produces native dlt state and a scan receipt. dbt validates that
        the selected routes belong to the same domain and current routing policy.
        """,
    )
    def reconcile_paperless():
        @task(inlets=[source, registered_sources, registered_routes], outlets=[raw_output])
        def inventory(*, outlet_events):
            _, python, state, private, policy = settings(domain, database)
            working_dir = state / "inventory"
            working_dir.mkdir(mode=0o700, exist_ok=True)
            report = run_module(python, "pipelines.paperless_inventory", {
                "policy": policy, "paperless": paperless_reader(private),
                "credentials": postgres(domain, "inventory", database),
                "state_dir": str(working_dir),
                "control_database": postgres(domain, "index_control", CONTROL_DB), "control_database_name": CONTROL_DB,
            })
            loads, tables = report.get("load_ids"), report.get("tables")
            if (not isinstance(loads, list) or not loads or not isinstance(tables, list)
                    or any(name not in observations for name in tables) or "paperless_scans" not in tables):
                raise RuntimeError("PDKP Paperless inventory requires a committed scan receipt")
            for name in tables:
                outlet_events[raw_output].add(observations[name], extra={"load_packages": len(loads)})
            emit_dataset_lineage(inputs=[PAPERLESS_LINEAGE])
            LOG.info("PDKP %s inventory: %d completed load packages", domain, len(loads))
            return loads

        @task(inlets=list(observations.values()), outlets=[validated_output, catalogue_output], do_xcom_push=False)
        def validate_routes(load_ids: list[str], *, outlet_events):
            profile, python, state, _, policy = settings(domain, database)
            context = get_current_context()
            run = hashlib.sha256(context["run_id"].encode()).hexdigest()
            artifacts = state / "dbt" / run
            artifacts.mkdir(mode=0o700, parents=True, exist_ok=True)
            models = postgres(domain, "dbt", database)
            report = run_module(python, "pdkp_knowledge.build_routes", {
                "binary": profile["dbt_binary"], "project_dir": str(ROOT / "dbt"), "artifacts_dir": str(artifacts),
                "attempt": context["ti"].try_number, "database": models, "policy": policy,
                "load_ids": load_ids,
            })
            passed = report.get("tests_passed")
            if report.get("validated") is not True or type(passed) is not int or passed < 1:
                raise RuntimeError("PDKP Paperless routes require successful dbt quality tests")
            receipt = run_module(python, "pdkp_knowledge.scan_receipt", {
                "policy": policy, "database": models, "load_ids": load_ids,
                "control_database": postgres(domain, "index_control", CONTROL_DB), "control_database_name": CONTROL_DB,
            })
            if receipt.get("recorded") is not True:
                raise RuntimeError("PDKP Paperless routes require a reconciliation receipt in the domain catalogue")
            outlet_events[catalogue_output].add(catalogue)
            outlet_events[validated_output].add(routes, extra={"tests_passed": passed, "load_ids": load_ids})
            LOG.info("PDKP %s routes: %d dbt tests passed", domain, passed)

        validate_routes(inventory())

    return reconcile_paperless()


def triggering_loads(context, routes: Asset, upstream_dag: str) -> list[str]:
    matching = [event for asset, events in context.get("triggering_asset_events", {}).items()
                if getattr(asset, "uri", asset) == routes.uri for event in events
                if getattr(event.source_dag_run, "dag_id", None) == upstream_dag]
    if not matching:
        raise AirflowSkipException("PDKP needs a verified domain route event")
    event = max(matching, key=lambda match: (match.timestamp, match.id))
    loads = event.extra.get("load_ids")
    passed = event.extra.get("tests_passed")
    if (not isinstance(loads, list) or not loads or any(
        not isinstance(value, str) or not LOAD_ID.fullmatch(value) for value in loads
    ) or type(passed) is not int or passed < 1):
        raise AirflowFailException("PDKP route event has no verified inventory load")
    return loads


def make_index_dag(domain: str):
    database = DOMAIN_TARGETS[domain][2]
    pg = postgres_namespace(DOMAIN_TARGETS[domain])
    routes = Asset(f"{pg}/pdkp_models/paperless_current_routes")
    current_scan = Asset(f"{pg}/pdkp_models/paperless_current_scan")
    candidates = Asset(f"{pg}/pdkp_index_raw/paperless_index_candidates")
    deliveries = Asset(f"{pg}/pdkp_models/paperless_index_deliveries")
    sources = Asset(f"{pg}/documents/sources")
    publications = Asset(f"{pg}/ingestion/index_publications")
    control = Asset(f"{CONTROL_NAMESPACE}/public/document_routes")
    revoked_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-index-revoked")
    candidate_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-index-candidates")
    validated_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-index-validated")
    published_output = AssetAlias(f"pdkp-{DEPLOYMENT.environment}-{domain}-index-published")

    def private_work():
        context = get_current_context()
        loads = triggering_loads(context, routes, f"pdkp.{domain}.reconcile_paperless")
        profile, python, state, private, policy = settings(domain, database, index=True)
        run = hashlib.sha256(context["run_id"].encode()).hexdigest()
        return profile, python, state, private, policy, context, loads, state / "runs" / run

    def activation_access():
        return {"database": postgres(domain, "activate", database),
                "control_database": postgres(domain, "index_control", CONTROL_DB), "control_database_name": CONTROL_DB}

    @dag(
        dag_id=f"pdkp.{domain}.index_paperless", schedule=[routes],
        start_date=datetime(2026, 12, 14, tzinfo=UTC), catchup=False, is_paused_upon_creation=True,
        max_active_runs=1, max_active_tasks=1, dagrun_timeout=timedelta(seconds=MAX_INDEX_STAGE_SECONDS, minutes=45),
        default_args={"owner": "PedroMglo", "pool": f"pdkp_{domain}_index", "pre_execute": assert_resources_ready,
                      "retries": 1, "retry_delay": timedelta(minutes=2), "execution_timeout": timedelta(minutes=10)},
        tags=["project:pdkp", f"domain:{domain}", "type:transformation", "criticality:medium"],
        description=f"Publish a verified Paperless documentary index for the {domain} domain.",
        doc_md="""Only a manager-authorized domain may run. A verified route event
        selects private work and applies revocations. Each candidate has its own dlt load,
        dbt quality result and publication transaction.
        """,
    )
    def index_paperless():
        @task(inlets=[routes, current_scan, sources, control], outlets=[revoked_output], show_return_value_in_logs=False)
        def prepare_index(*, outlet_events):
            profile, python, _, private, policy, _, loads, run_dir = private_work()
            result = run_module(python, INDEX_MODULE, {
                "action": "prepare", "run_dir": str(run_dir), "max_documents": profile["max_index_documents"],
                "policy": policy, "load_ids": loads, "paperless": paperless_reader(private),
                "page_policy": private_json(private, "index_policy.json")["page_policy"], **activation_access(),
            })
            targets, revoked, remaining = (result.get(name) for name in ("targets", "revoked", "remaining"))
            if (not isinstance(targets, list) or any(
                not isinstance(value, str) or not WORK_REFERENCE.fullmatch(value) for value in targets
            ) or len(set(targets)) != len(targets) or type(revoked) is not int or revoked < 0
                    or type(remaining) is not int or remaining < 0):
                raise RuntimeError("PDKP index selection did not return valid work references")
            if revoked:
                for dataset in (sources, control):
                    outlet_events[revoked_output].add(dataset, extra={"revoked": revoked})
            LOG.info("PDKP %s index: %d scheduled, %d deferred, %d revoked", domain, len(targets), remaining, revoked)
            return targets

        @task_group
        def deliver(target):
            @task(inlets=[routes], outlets=[candidate_output], show_return_value_in_logs=False, multiple_outputs=False,
                  execution_timeout=timedelta(seconds=MAX_INDEX_STAGE_SECONDS, minutes=5))
            def stage(target: str, *, outlet_events):
                profile, python, state, private, policy, _, loads, run_dir = private_work()
                index_policy = private_json(private, "index_policy.json")
                page_policy = index_policy["page_policy"]
                stage_timeout = index_policy.get("stage_timeout_seconds", MAX_INDEX_STAGE_SECONDS)
                if type(stage_timeout) is not int or not 1 <= stage_timeout <= MAX_INDEX_STAGE_SECONDS:
                    raise AirflowFailException("The private index stage timeout is outside the reviewed bounds")
                gpu_socket = DEPLOYMENT.path("pdkp_index_gpu") / "inference.sock"
                if not gpu_socket.is_socket():
                    raise AirflowFailException("PDKP private inference socket is unavailable")
                work = state / "dlt"
                work.mkdir(mode=0o700, exist_ok=True)
                result = run_module(python, INDEX_MODULE, {
                    "action": "stage", "target": target, "run_dir": str(run_dir), "load_ids": loads, "policy": policy,
                    "paperless": paperless_reader(private), "database": postgres(domain, "index_writer", database),
                    "state_dir": str(work), "pdf_python": str(python), "page_policy": page_policy,
                    "gpu_socket": str(gpu_socket), "gpu_relay_uid": profile["gpu_relay_uid"],
                }, stage_timeout=stage_timeout)
                receipt = {name: result[name] for name in ("delivery_key", "batch_id", "load_id")}
                if (not re.fullmatch(r"[a-f0-9]{64}", receipt["delivery_key"])
                        or str(UUID(receipt["batch_id"])) != receipt["batch_id"]
                        or not LOAD_ID.fullmatch(receipt["load_id"]) or type(result.get("existing")) is not bool):
                    raise RuntimeError("PDKP index preparation did not return a valid delivery receipt")
                if not result["existing"]:
                    outlet_events[candidate_output].add(candidates, extra={"completed_loads": 1})
                return receipt

            @task(inlets=[routes, candidates], outlets=[validated_output], show_return_value_in_logs=False,
                  multiple_outputs=False)
            def quality(target: str, receipt: dict, *, outlet_events):
                profile, python, _, _, policy, context, loads, run_dir = private_work()
                if not WORK_REFERENCE.fullmatch(target):
                    raise AirflowFailException("PDKP received an invalid private work reference")
                artifacts = run_dir / "dbt" / target
                artifacts.mkdir(mode=0o700, parents=True, exist_ok=True)
                report = run_module(python, "pdkp_knowledge.build_routes", {
                    "binary": profile["dbt_binary"], "project_dir": str(ROOT / "dbt"), "artifacts_dir": str(artifacts),
                    "attempt": context["ti"].try_number, "database": postgres(domain, "dbt", database),
                    "policy": policy, "load_ids": loads, "index_receipts": [receipt],
                })
                passed = report.get("tests_passed")
                if report.get("validated") is not True or type(passed) is not int or passed < 1:
                    raise RuntimeError("PDKP index publication needs a successful dbt quality result")
                outlet_events[validated_output].add(deliveries, extra={"tests_passed": passed})
                return receipt

            @task(inlets=[routes, deliveries], outlets=[published_output], do_xcom_push=False)
            def publish(target: str, receipt: dict, *, outlet_events):
                _, python, _, private, policy, _, loads, run_dir = private_work()
                result = run_module(python, INDEX_MODULE, {
                    "action": "publish", "target": target, "run_dir": str(run_dir), "load_ids": loads,
                    "receipt": receipt, "policy": policy, "paperless": paperless_reader(private),
                    "page_policy": private_json(private, "index_policy.json")["page_policy"], **activation_access(),
                })
                if result.get("batch_id") != receipt["batch_id"] or type(result.get("already_active")) is not bool:
                    raise RuntimeError("PDKP did not confirm the requested index publication")
                if not result["already_active"]:
                    outlet_events[published_output].add(publications, extra={
                        "published": 1, "batch_id": receipt["batch_id"], "candidate_load_id": receipt["load_id"],
                    })
                    for dataset in (sources, control):
                        outlet_events[published_output].add(dataset, extra={"published": 1})

            publish(target, quality(target, stage(target)))

        deliver.expand(target=prepare_index())

    return index_paperless()


make_domain_dag("home")
make_domain_dag("personal")
make_index_dag("home")
make_index_dag("personal")
