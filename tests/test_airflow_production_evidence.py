from copy import deepcopy
from uuid import UUID, uuid4

import pytest

from scripts import airflow_production_evidence as evidence


def test_drive_archive_targets_match_the_reviewed_production_bindings():
    release = "a" * 40
    pg = {"host": "db.prod.internal", "port": 5432, "schema": "pdkp"}
    paperless = {"host": "paperless.prod.internal", "port": 8000}

    def envelope(kind, name, request):
        return {"kind": kind, "id": name, "project_id": "pdkp", "environment": "production", "commit": release,
                "request": {kind: request}, "bindings": {kind: request.copy()}}

    raw = envelope("connection", "pdkp_postgres_raw", pg)
    writer = envelope("connection", "pdkp_postgres_archive", pg)
    archive = envelope("access", "pdkp_paperless_api", paperless)
    project = {"commit": release, "resource_envelopes": [raw, writer, archive]}
    assert evidence.archive_targets(project) == {"postgres": {"host": pg["host"], "port": 5432, "database": "pdkp"},
                                                 "paperless": paperless}
    writer["bindings"]["connection"]["schema"] = "other"
    with pytest.raises(evidence.EvidenceError, match="one database"):
        evidence.archive_targets(project)


def test_scheduled_run_rejects_manual_or_mixed_version_history():
    release = "a" * 40
    dag = evidence.DRIVE_DAG
    run = {"dag_id": dag, "dag_run_id": "selected", "state": "success", "run_type": "scheduled",
           "triggered_by": "timetable", "bundle_version": release,
           "dag_versions": [{"id": str(uuid4()), "bundle_version": release}],
           "start_date": "2026-12-14T01:00:00Z", "end_date": "2026-12-14T01:40:00Z"}
    live = {"dag_id": dag, "bundle_version": release, "is_paused": False, "is_stale": False,
            "scheduling_state": "active"}

    def airflow(path):
        return run if "/dagRuns/" in path else live

    assert evidence.airflow_run(airflow, dag, "selected", release)[0]["run_type"] == "scheduled"
    for changed in ({"run_type": "manual"}, {"dag_versions": [*run["dag_versions"], {"bundle_version": "b" * 40}]}):
        previous = run.copy()
        run.update(changed)
        with pytest.raises(evidence.EvidenceError, match="successful scheduled"):
            evidence.airflow_run(airflow, dag, "selected", release)
        run.update(previous)


def test_lineage_requires_the_same_dag_version_root_and_verified_dataset():
    dag = evidence.DRIVE_DAG
    root, version, run_id, dataset_version = (str(uuid4()) for _ in range(4))
    job = {"namespace": evidence.NAMESPACE, "name": dag}
    paperless = ("paperless://pdkp-paperless-api:8000/production", "api/documents")
    selected = {"marquez_run_id": root, "dag_run_id": "selected", "dag_version_ids": [version]}
    observed = {"id": run_id, "state": "COMPLETED", "jobVersion": {**job, "name": f"{dag}.publish"},
                "facets": {"airflow": {"dagRun": {"dag_id": dag, "run_id": "selected"},
                                       "taskInstance": {"state": "success", "dag_version_id": version}},
                           "parent": {"job": job, "run": {"runId": root}}},
                "inputDatasetVersions": [],
                "outputDatasetVersions": [{"datasetVersionId": {"namespace": paperless[0], "name": paperless[1],
                                                                 "version": dataset_version}}]}
    matches = evidence.task_lineage(lambda _: {"runs": [observed]}, dag, selected, "publish", outputs=[paperless])
    assert matches[(None, -1)]["datasets"]["output"][0]["versions"] == [dataset_version]
    raw_table = ("postgres://fixture:5432", "fixture.pdkp_raw.paperless_sources")
    matches = evidence.task_lineage(lambda _: {"runs": [observed]}, dag, selected, "publish",
                                    outputs=[paperless], optional_outputs=[raw_table])
    assert [row["name"] for row in matches[(None, -1)]["datasets"]["output"]] == [paperless[1]]
    for changes in ("root", "version", "dataset"):
        different = deepcopy(observed)
        if changes == "root":
            different["facets"]["parent"]["run"]["runId"] = str(uuid4())
        elif changes == "version":
            different["facets"]["airflow"]["taskInstance"]["dag_version_id"] = str(uuid4())
        else:
            different["outputDatasetVersions"][0]["datasetVersionId"]["namespace"] = "paperless://other-instance/production"
        with pytest.raises(evidence.EvidenceError, match="expected lineage"):
            evidence.task_lineage(lambda _: {"runs": [different]}, dag, selected, "publish", outputs=[paperless])


def test_drive_archive_can_confirm_the_unchanged_inventory_on_a_later_run(monkeypatch):
    release = "a" * 40
    archive = {"dag_run_id": "confirmation", "start_date": "2026-12-14T02:00:00Z"}
    earlier = {"dag_run_id": "inventory", "end_date": "2026-12-14T01:00:00Z"}
    raw = ("postgres://fixture:5432", "fixture.pdkp_raw.drive_inventory")
    receipts = ("postgres://fixture:5432", "fixture.pdkp_archive.drive_publications")
    paperless = ("paperless://pdkp-paperless-api:8000/production", "api/documents")
    calls = []

    def airflow_run(_read, dag, run_id, sha):
        assert (dag, run_id, sha) == (evidence.DRIVE_DAG, earlier["dag_run_id"], release)
        return earlier.copy(), "unused"

    def task_lineage(_read, dag, selected, task, *, inputs, outputs):
        calls.append((dag, selected["dag_run_id"], task, inputs, outputs))
        return {(None, -1): task}

    monkeypatch.setattr(evidence, "airflow_run", airflow_run)
    monkeypatch.setattr(evidence, "dag_lineage", lambda *_: "root-id")
    monkeypatch.setattr(evidence, "task_lineage", task_lineage)
    evidence.drive_lineage(None, None, archive, release, "inventory", raw, receipts, paperless)
    assert calls == [(evidence.DRIVE_DAG, "inventory", "inventory", [evidence.DRIVE], [raw]),
                     (evidence.DRIVE_DAG, "confirmation", "publish", [evidence.DRIVE, raw], [paperless, receipts])]
    assert archive["task_lineage"] == {"publish": "publish"}
    assert archive["inventory_run"]["task_lineage"] == {"inventory": "inventory"}
    earlier["end_date"] = "2026-12-14T02:01:00Z"
    with pytest.raises(evidence.EvidenceError, match="must precede"):
        evidence.drive_lineage(None, None, archive, release, "inventory", raw, receipts, paperless)


def test_index_publication_requires_a_native_asset_event_for_the_mapped_lineage():
    dag = evidence.INDEX["home"]
    run = {"dag_run_id": "asset_triggered__scheduled", "start_date": "2026-12-14T01:00:00Z",
           "end_date": "2026-12-14T01:40:00Z"}
    target = "postgres://fixture:5432/home/ingestion/index_publications"
    event = {"id": 27, "uri": target, "source_dag_id": dag, "source_run_id": run["dag_run_id"],
             "source_task_id": "deliver.publish", "source_map_index": 4, "timestamp": "2026-12-14T01:36:00Z",
             "source_region_id": str(UUID(int=0)), "source_region_index": -1,
             "extra": {"batch_id": str(uuid4()), "candidate_load_id": "123.4"}}
    key = (None, 4)
    publish_key = (*key, event["extra"]["batch_id"], event["extra"]["candidate_load_id"])
    stages = {f"deliver.{item}": {key: {"marquez_run_id": str(uuid4())}} for item in ("stage", "quality")}
    stages["deliver.publish"] = {publish_key: {"marquez_run_id": str(uuid4())}}

    def airflow(path):
        assert path.startswith(f"/api/v2/assets/events?source_dag_id={dag}&source_run_id={run['dag_run_id']}")
        return {"asset_events": [event]}

    (record,) = evidence.index_publication_events(airflow, dag, run, target, stages).values()
    assert record == {"asset_event_id": 27, "map_index": 4, "region_index": None, **event["extra"],
                      "marquez_runs": {"deliver.stage": stages["deliver.stage"][key]["marquez_run_id"],
                                       "deliver.quality": stages["deliver.quality"][key]["marquez_run_id"],
                                       "deliver.publish": stages["deliver.publish"][publish_key]["marquez_run_id"]}}
    for changed in ({"source_run_id": "old-run"}, {"source_map_index": 3}, {"uri": target.replace("home", "personal")},
                    {"extra": event["extra"] | {"candidate_load_id": "other.4"}},
                    {"extra": event["extra"] | {"batch_id": str(uuid4())}}):
        with pytest.raises(evidence.EvidenceError, match="publication receipt"):
            evidence.index_publication_events(lambda _: {"asset_events": [event | changed]}, dag, run, target, stages)
    with pytest.raises(evidence.EvidenceError, match="outside the selected execution"):
        evidence.index_publication_events(lambda _: {"asset_events": [event | {"timestamp": "2026-12-14T00:36:00Z"}]},
                                          dag, run, target, stages)
    with pytest.raises(evidence.EvidenceError, match="ambiguous publication"):
        evidence.index_publication_events(lambda _: {"asset_events": [event, event | {"id": 28}]}, dag, run, target, stages)


def test_publish_lineage_distinguishes_two_attempts_for_the_same_mapped_item():
    dag = evidence.INDEX["home"]
    root, version, original, rerun = (str(uuid4()) for _ in range(4))
    job = {"namespace": evidence.NAMESPACE, "name": dag}
    dataset = ("postgres://fixture:5432", "home.ingestion.index_publications")
    uri = "postgres://fixture:5432/home/ingestion/index_publications"
    selected = {"marquez_run_id": root, "dag_run_id": "selected", "dag_version_ids": [version]}
    receipt = {"batch_id": str(uuid4()), "candidate_load_id": "first.1"}
    completed = {"id": original, "state": "COMPLETED", "jobVersion": {**job, "name": f"{dag}.deliver.publish"},
                 "facets": {"airflow": {"dagRun": {"dag_id": dag, "run_id": "selected"},
                                         "taskInstance": {"state": "success", "dag_version_id": version, "map_index": 2},
                                         "task": {"outlets_list": [{"uri": uri, "type": "asset_event_from_alias",
                                                                    "extra": receipt}]}},
                            "parent": {"job": job, "run": {"runId": root}}},
                 "inputDatasetVersions": [],
                 "outputDatasetVersions": [{"datasetVersionId": {"namespace": dataset[0], "name": dataset[1],
                                                                  "version": str(uuid4())}}]}
    repeated = deepcopy(completed)
    repeated["id"] = rerun
    repeated["facets"]["airflow"]["task"]["outlets_list"][0]["extra"]["candidate_load_id"] = "second.1"
    matches = evidence.task_lineage(lambda _: {"runs": [repeated, completed]}, dag, selected, "deliver.publish",
                                    outputs=[dataset], publication_uri=uri)
    assert matches[(None, 2, receipt["batch_id"], "first.1")]["marquez_run_id"] == original
    assert matches[(None, 2, receipt["batch_id"], "second.1")]["marquez_run_id"] == rerun


def test_upstream_route_event_must_be_marked_as_the_actual_trigger():
    downstream, upstream = evidence.INDEX["home"], evidence.RECONCILE["home"]
    uri = "postgres://example/home/pdkp_models/paperless_current_routes"
    ref = {"dag_id": downstream, "run_id": "consumer", "triggering": True}
    trigger = {"uri": uri, "id": 6, "source_dag_id": upstream, "source_task_id": "validate_routes",
               "source_run_id": "origin", "created_dagruns": [ref]}
    included = trigger | {"id": 5, "source_run_id": "older", "created_dagruns": [ref | {"triggering": False}]}
    args = (uri, upstream, "origin", downstream, "consumer")
    assert evidence.triggering_route_event([included, trigger], *args)["id"] == 6
    with pytest.raises(evidence.EvidenceError, match="missing or ambiguous"):
        evidence.triggering_route_event([included], *args)
    with pytest.raises(evidence.EvidenceError, match="different run"):
        evidence.triggering_route_event([trigger | {"source_run_id": "wrong"}], *args)
