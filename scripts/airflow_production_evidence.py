"""Read the effective production release and correlate selected Airflow and Marquez runs."""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from knowledge.backup import publish_file

DRIVE_DAG = "pdkp.documents.drive_archive"
RECONCILE = {domain: f"pdkp.{domain}.reconcile_paperless" for domain in ("home", "personal")}
INDEX = {domain: f"pdkp.{domain}.index_paperless" for domain in RECONCILE}
DAGS = (DRIVE_DAG, *RECONCILE.values(), *INDEX.values())
NAMESPACE = "data-platform-production"
DRIVE = ("gdrive://pdkp-production", "approved-root")


class EvidenceError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise EvidenceError(message)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args, **_kwargs):
        return None


def reader(base, token):
    endpoint = urlsplit(base)
    require(endpoint.hostname and not (endpoint.username or endpoint.password or endpoint.query or endpoint.fragment)
            and (endpoint.scheme == "https" or endpoint.scheme == "http"
                 and endpoint.hostname in {"localhost", "127.0.0.1", "::1"}), "Invalid private API endpoint")
    opener = build_opener(ProxyHandler({}), NoRedirect())
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    def get(path):
        with opener.open(Request(base.rstrip("/") + path, headers=headers), timeout=20) as response:
            return json.load(response)

    return get


def check_deployment(receipt, release):
    require(re.fullmatch(r"[0-9a-f]{40}", release), "Expected the complete release SHA")
    projects = [project for project in receipt["projects"] if project["id"] == "pdkp"]
    require(receipt["status"] == "PASS" and len(projects) == 1, "No effective PDKP deployment in this receipt")
    project = projects[0]
    require(project["enabled"] is True and project["environment"] == "production" and project["commit"] == release
            and "pdkp" not in receipt.get("deferred_projects", {}), "Receipt does not confirm the requested PROD release")
    require({dag: version for dag, version in receipt["observed_versions"].items() if dag.startswith("pdkp.")}
            == dict.fromkeys(DAGS, release), "Manager DAG inventory differs from the requested release")
    return project


def reviewed_binding(project, kind, name):
    matches = [item for item in project["resource_envelopes"] if (item["kind"], item["id"]) == (kind, name)]
    require(len(matches) == 1, f"Missing or ambiguous reviewed binding for {name}")
    entry = matches[0]
    require(entry["project_id"] == "pdkp" and entry["environment"] == "production"
            and entry["commit"] == project["commit"], f"{name} belongs to another release or environment")
    return entry.get("bindings", {}).get(kind, entry["request"][kind])


def host_port(binding):
    host, port = binding["host"], binding["port"]
    if ":" in host:
        host = f"[{host}]"
    return f"{host}:{port}"


def archive_targets(project):
    raw = reviewed_binding(project, "connection", "pdkp_postgres_raw")
    archive = reviewed_binding(project, "connection", "pdkp_postgres_archive")
    paperless = reviewed_binding(project, "access", "pdkp_paperless_api")
    fields = ("host", "port", "schema")
    require(tuple(raw[key] for key in fields) == tuple(archive[key] for key in fields),
            "Drive inventory and publication must use one database")
    return {"postgres": {"host": archive["host"], "port": archive["port"], "database": archive["schema"]},
            "paperless": {"host": paperless["host"], "port": paperless["port"]}}


def airflow_run(airflow, dag, run_id, release):
    path = f"/api/v2/dags/{dag}"
    current = airflow(path)
    require(current["dag_id"] == dag and current["bundle_version"] == release and current["is_paused"] is False
            and current["is_stale"] is False and current["scheduling_state"] == "active", f"{dag}: inactive or wrong SHA")
    path += f"/dagRuns/{quote(run_id, safe='')}"
    run = airflow(path)
    kind, trigger = ("asset_triggered", "asset") if dag in INDEX.values() else ("scheduled", "timetable")
    require(run["dag_id"] == dag and run["dag_run_id"] == run_id and run["state"] == "success"
            and run["run_type"] == kind and run["triggered_by"] == trigger
            and run["bundle_version"] == release and bool(run["dag_versions"])
            and all(version["bundle_version"] == release for version in run["dag_versions"]),
            f"{dag}: run is not a successful {kind} execution of the selected SHA")
    dates = [datetime.fromisoformat(run[key]) for key in ("start_date", "end_date")]
    require(all(date.utcoffset() is not None for date in dates) and dates[0] <= dates[1], f"{dag}: invalid run interval")
    result = {key: run[key] for key in ("dag_run_id", "run_type", "start_date", "end_date")}
    result["dag_version_ids"] = sorted(str(UUID(version["id"])) for version in run["dag_versions"])
    return result, path


def job_runs(marquez, job):
    path = f"/api/v1/namespaces/{NAMESPACE}/jobs/{job}/runs"
    limit = 100
    offset = 0
    while True:
        runs = marquez(f"{path}?limit={limit}&offset={offset}")["runs"]
        for run in runs:
            version = run.get("jobVersion") or {}
            if run["state"] == "COMPLETED" and (version.get("namespace"), version.get("name")) == (NAMESPACE, job):
                yield run
        if len(runs) < limit:
            break
        offset += limit


def dag_lineage(marquez, dag, run_id):
    for run in job_runs(marquez, dag):
        facet = run["facets"].get("airflowDagRun", {}).get("dagRun", {})
        if (facet.get("dag_id"), facet.get("run_id")) == (dag, run_id):
            return str(UUID(run["id"]))
    raise EvidenceError(f"{dag}: no completed Marquez DAG run for this Airflow run")


def task_lineage(marquez, dag, selected, task, *, inputs=(), outputs=(), optional_outputs=()):
    matches = {}
    expected = {"input": set(inputs), "output": set(outputs)}
    included = {"input": expected["input"], "output": expected["output"].union(optional_outputs)}
    for run in job_runs(marquez, f"{dag}.{task}"):
        parent = run["facets"].get("parent", {})
        job = parent.get("job", {})
        airflow = run["facets"].get("airflow", {})
        dag_run = airflow.get("dagRun", {})
        if (job.get("namespace"), job.get("name"), parent.get("run", {}).get("runId")) != (
            NAMESPACE, dag, selected["marquez_run_id"]
        ):
            continue
        if (dag_run.get("dag_id"), dag_run.get("run_id")) != (dag, selected["dag_run_id"]):
            continue
        instance = airflow.get("taskInstance", {})
        if instance.get("state") != "success" or instance.get("dag_version_id") not in selected["dag_version_ids"]:
            continue
        observed = {}
        for side, wanted in included.items():
            observed[side] = {}
            for entry in run[f"{side}DatasetVersions"]:
                dataset = entry["datasetVersionId"]
                key = dataset["namespace"], dataset["name"]
                if key in wanted:
                    observed[side].setdefault(key, set()).add(str(UUID(dataset["version"])))
        if all(observed[side].keys() >= wanted for side, wanted in expected.items()):
            key = instance.get("region_index"), instance.get("map_index", -1)
            datasets = {side: [{"namespace": namespace, "name": name, "versions": sorted(versions)}
                               for (namespace, name), versions in sorted(values.items())]
                        for side, values in observed.items()}
            matches.setdefault(key, {"marquez_run_id": str(UUID(run["id"])), "datasets": datasets})
            if not task.startswith("deliver."):
                break
    require(matches, f"{dag}.{task}: no successful task with the expected lineage for this run")
    return matches


def drive_lineage(airflow, marquez, archive, release, inventory_run, inventory_table, receipts_table, paperless):
    inventory = archive
    if inventory_run and inventory_run != archive["dag_run_id"]:
        inventory, _ = airflow_run(airflow, DRIVE_DAG, inventory_run, release)
        require(datetime.fromisoformat(inventory["end_date"]) <= datetime.fromisoformat(archive["start_date"]),
                "The inventory load must precede the selected archive run")
        inventory["marquez_run_id"] = dag_lineage(marquez, DRIVE_DAG, inventory_run)
        archive["inventory_run"] = inventory
    observed = task_lineage(marquez, DRIVE_DAG, inventory, "inventory", inputs=[DRIVE], outputs=[inventory_table])
    inventory.setdefault("task_lineage", {})["inventory"] = next(iter(observed.values()))
    observed = task_lineage(marquez, DRIVE_DAG, archive, "publish", inputs=[DRIVE, inventory_table],
                            outputs=[paperless, receipts_table])
    archive.setdefault("task_lineage", {})["publish"] = next(iter(observed.values()))


def collect(airflow, marquez, receipt, selection):
    release, runs = (selection[key] for key in ("release", "runs"))
    project = check_deployment(receipt, release)
    require(set(runs) == set(DAGS), "Incomplete production selection")
    paperless = reviewed_binding(project, "access", "pdkp_paperless_api")
    paperless_dataset = (f"paperless://{host_port(paperless)}/production", "api/documents")
    roles = {"drive": "pdkp_postgres_raw", **{domain: f"pdkp_{domain}_inventory" for domain in RECONCILE}}
    connections = {slot: reviewed_binding(project, "connection", name) for slot, name in roles.items()}
    pg = {slot: (f"postgres://{host_port(binding)}", binding["schema"]) for slot, binding in connections.items()}
    require(pg["home"] != pg["personal"], "Overlapping PostgreSQL domain targets")

    def table(slot, name):
        namespace, database = pg[slot]
        return namespace, f"{database}.{name}"

    evidence, endpoints = {}, {}
    for dag in DAGS:
        evidence[dag], endpoints[dag] = airflow_run(airflow, dag, runs[dag], release)
        evidence[dag]["marquez_run_id"] = dag_lineage(marquez, dag, runs[dag])

    def task(dag, name, **datasets):
        return task_lineage(marquez, dag, evidence[dag], name, **datasets)

    def record(dag, name, **datasets):
        evidence[dag].setdefault("task_lineage", {})[name] = next(iter(task(dag, name, **datasets).values()))

    drive_lineage(airflow, marquez, evidence[DRIVE_DAG], release, selection.get("drive_inventory_run_id"),
                  table("drive", "pdkp_raw.drive_inventory"), table("drive", "pdkp_archive.drive_publications"),
                  paperless_dataset)
    for domain, upstream in RECONCILE.items():
        downstream = INDEX[domain]
        scans, sources = (table(domain, f"pdkp_raw.{name}") for name in ("paperless_scans", "paperless_sources"))
        routes = table(domain, "pdkp_models.paperless_current_routes")
        record(upstream, "inventory", inputs=[paperless_dataset], outputs=[scans], optional_outputs=[sources])
        record(upstream, "validate_routes", inputs=[scans, sources], outputs=[routes])
        namespace, database = pg[domain]
        route_uri = f"{namespace}/{database}/pdkp_models/paperless_current_routes"
        page = airflow(endpoints[downstream] + "/upstreamAssetEvents")
        events = [event for event in page["asset_events"] if event["uri"] == route_uri]
        require(events, f"{downstream}: missing upstream route event")
        event = max(events, key=lambda value: datetime.fromisoformat(value["timestamp"]))
        require((event["source_dag_id"], event["source_task_id"], event["source_run_id"])
                == (upstream, "validate_routes", runs[upstream]), f"{downstream}: route came from a different run")
        evidence[downstream]["route_event_id"] = event["id"]
        record(downstream, "prepare_index", inputs=[routes])
        candidates = table(domain, "pdkp_index_raw.paperless_index_candidates")
        deliveries = table(domain, "pdkp_models.paperless_index_deliveries")
        stages = {
            "deliver.stage": task(downstream, "deliver.stage", inputs=[routes], outputs=[candidates]),
            "deliver.quality": task(downstream, "deliver.quality", inputs=[candidates], outputs=[deliveries]),
            "deliver.publish": task(downstream, "deliver.publish", inputs=[routes, deliveries],
                                    outputs=[table(domain, "ingestion.index_publications"), table(domain, "documents.sources")]),
        }
        common = set.intersection(*(set(matches) for matches in stages.values()))
        mapped = [key for key in common if key[1] >= 0]
        require(mapped, f"{downstream}: no mapped item completed the full indexing chain")
        selected = min(mapped, key=lambda key: (key[0] or 0, key[1]))
        evidence[downstream]["task_lineage"].update({name: matches[selected] for name, matches in stages.items()})
    return evidence


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path, help="Current Airflow-Management production deployment receipt")
    parser.add_argument("selection", type=Path, help="Release and five Airflow run IDs")
    parser.add_argument("output", type=Path, help="New private evidence file")
    args = parser.parse_args()
    try:
        before = args.receipt.read_bytes()
        receipt, selection = json.loads(before), json.loads(args.selection.read_bytes())
        project = check_deployment(receipt, selection["release"])
        drive_targets = archive_targets(project)
        token = os.environ["PDKP_PROD_AIRFLOW_TOKEN"]
        require(token.strip(), "Missing read-only Airflow token")
        airflow = reader(os.environ["PDKP_PROD_AIRFLOW_URL"], token)
        marquez = reader(os.environ["PDKP_PROD_MARQUEZ_URL"], os.environ.get("PDKP_PROD_MARQUEZ_TOKEN"))
        runs = collect(airflow, marquez, receipt, selection)
        for dag in DAGS:
            current, _ = airflow_run(airflow, dag, selection["runs"][dag], selection["release"])
            require(all(runs[dag][key] == value for key, value in current.items()), f"{dag}: run changed during collection")
        if inventory := runs[DRIVE_DAG].get("inventory_run"):
            current, _ = airflow_run(airflow, DRIVE_DAG, inventory["dag_run_id"], selection["release"])
            require(all(inventory[key] == value for key, value in current.items()), "Drive inventory changed during collection")
        require(args.receipt.read_bytes() == before, "Deployment changed during the evidence collection")
        report = {"version": 1, "environment": "production", "release": selection["release"],
                  "observed_at": datetime.now(UTC).isoformat(), "manager_commit": receipt["manager_commit"],
                  "deployment_receipt_sha256": hashlib.sha256(before).hexdigest(), "dags": runs,
                  "drive_archive_targets": drive_targets}
        with TemporaryDirectory(dir=args.output.parent) as directory:
            pending = Path(directory) / "production-evidence.json"
            with os.fdopen(os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
                json.dump(report, stream, sort_keys=True)
                stream.write("\n")
            publish_file(pending, args.output)
    except EvidenceError as error:
        print(f"Production evidence incomplete: {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Production evidence collection failed ({type(error).__name__})", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
