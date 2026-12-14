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
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID

from knowledge.backup import publish_file

DRIVE_DAG = "pdkp.documents.drive_archive"
RECONCILE = {domain: f"pdkp.{domain}.reconcile_paperless" for domain in ("home", "personal")}
INDEX = {domain: f"pdkp.{domain}.index_paperless" for domain in RECONCILE}
DAGS = (DRIVE_DAG, *RECONCILE.values(), *INDEX.values())
NAMESPACE = "data-platform-production"
DRIVE = ("gdrive://pdkp-production", "approved-root")
LOAD_ID = re.compile(r"[A-Za-z0-9._-]{1,128}")
INDEX_PUBLISH_TASK = "deliver.publish"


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


def task_lineage(marquez, dag, selected, task, *, inputs=(), outputs=(), optional_outputs=(), publication_uri=None):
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
            record = {"marquez_run_id": str(UUID(run["id"])), "datasets": datasets}
            if publication_uri is None:
                matches.setdefault(key, record)
            else:
                for outlet in airflow.get("task", {}).get("outlets_list", []):
                    extra = outlet.get("extra") or {}
                    batch, load = extra.get("batch_id"), extra.get("candidate_load_id")
                    if (outlet["uri"] == publication_uri and outlet["type"] == "asset_event_from_alias"
                            and isinstance(batch, str) and isinstance(load, str)):
                        matches.setdefault((*key, batch, load), record)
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


def index_publication_events(airflow, dag, run, uri, stages):
    keys = set(stages["deliver.stage"]) & set(stages["deliver.quality"])
    publishers = stages[INDEX_PUBLISH_TASK]
    source = (dag, run["dag_run_id"], INDEX_PUBLISH_TASK)
    params = dict(zip(("source_dag_id", "source_run_id", "source_task_id"), source, strict=True))
    start, end = (datetime.fromisoformat(run[field]) for field in ("start_date", "end_date"))
    limit, offset = 100, 0
    found = {}
    while True:
        path = "/api/v2/assets/events?" + urlencode(params | {"limit": limit, "offset": offset})
        events = airflow(path)["asset_events"]
        for event in events:
            region = event.get("source_region_id")
            region_index = event.get("source_region_index") if region and UUID(region).int else None
            key = region_index, event["source_map_index"]
            if (event["uri"] != uri or key not in keys or key[1] < 0
                    or (event["source_dag_id"], event["source_run_id"], event["source_task_id"]) != source):
                continue
            extra = event["extra"]
            require(isinstance(extra, dict), f"{dag}: publication event is missing its batch receipt")
            batch, load = extra.get("batch_id"), extra.get("candidate_load_id")
            require(isinstance(batch, str) and str(UUID(batch)) == batch and isinstance(load, str)
                    and LOAD_ID.fullmatch(load), f"{dag}: invalid publication receipt")
            publisher = publishers.get((*key, batch, load))
            if publisher is None:
                continue
            observed = datetime.fromisoformat(event["timestamp"])
            require(observed.utcoffset() is not None and start <= observed <= end,
                    f"{dag}: publication event is outside the selected execution")
            require(key not in found, f"{dag}: ambiguous publication receipts for one mapped task")
            found[key] = {"asset_event_id": event["id"], "map_index": key[1], "region_index": key[0],
                          "batch_id": batch, "candidate_load_id": load,
                          "marquez_runs": {"deliver.stage": stages["deliver.stage"][key]["marquez_run_id"],
                                           "deliver.quality": stages["deliver.quality"][key]["marquez_run_id"],
                                           INDEX_PUBLISH_TASK: publisher["marquez_run_id"]}}
        if len(events) < limit:
            break
        offset += limit
    require(found, f"{dag}: no mapped item completed the full indexing chain with a publication receipt")
    require(len({record["batch_id"] for record in found.values()}) == len(found), f"{dag}: duplicate published batch")
    return dict(sorted(found.items(), key=lambda item: (item[0][0] or 0, item[0][1])))


def triggering_route_event(events, uri, upstream, upstream_run, downstream, downstream_run):
    refs = [event for event in events if event["uri"] == uri and any(
        (run["dag_id"], run["run_id"]) == (downstream, downstream_run) and run["triggering"] is True
        for run in event["created_dagruns"]
    )]
    require(len(refs) == 1, f"{downstream}: missing or ambiguous triggering route event")
    event = refs[0]
    require((event["source_dag_id"], event["source_task_id"], event["source_run_id"])
            == (upstream, "validate_routes", upstream_run), f"{downstream}: route came from a different run")
    return event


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
        event = triggering_route_event(page["asset_events"], route_uri, upstream, runs[upstream], downstream, runs[downstream])
        loads = (event.get("extra") or {}).get("load_ids")
        require(isinstance(loads, list) and loads and all(isinstance(load, str) and LOAD_ID.fullmatch(load)
                                                         for load in loads), f"{downstream}: missing verified route loads")
        evidence[downstream]["route_event_id"] = event["id"]
        evidence[downstream]["route_load_ids"] = loads
        record(downstream, "prepare_index", inputs=[routes])
        candidates = table(domain, "pdkp_index_raw.paperless_index_candidates")
        deliveries = table(domain, "pdkp_models.paperless_index_deliveries")
        publication_uri = f"{namespace}/{database}/ingestion/index_publications"
        stages = {
            "deliver.stage": task(downstream, "deliver.stage", inputs=[routes], outputs=[candidates]),
            "deliver.quality": task(downstream, "deliver.quality", inputs=[candidates], outputs=[deliveries]),
            INDEX_PUBLISH_TASK: task(downstream, INDEX_PUBLISH_TASK, inputs=[routes, deliveries],
                                     outputs=[table(domain, "ingestion.index_publications"), table(domain, "documents.sources")],
                                     publication_uri=publication_uri),
        }
        published = index_publication_events(airflow, downstream, evidence[downstream], publication_uri, stages)
        evidence[downstream]["index_publications"] = list(published.values())
        selected = next(iter(published))
        proof = published[selected]
        publication_key = (*selected, proof["batch_id"], proof["candidate_load_id"])
        evidence[downstream]["task_lineage"].update({
            "deliver.stage": stages["deliver.stage"][selected],
            "deliver.quality": stages["deliver.quality"][selected],
            INDEX_PUBLISH_TASK: stages[INDEX_PUBLISH_TASK][publication_key],
        })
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
