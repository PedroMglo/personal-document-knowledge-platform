import json
from pathlib import Path
from subprocess import TimeoutExpired
from unittest.mock import Mock

import pytest
import yaml

from knowledge import airflow_backup_cycle as cycle


@pytest.fixture
def operation(tmp_path, monkeypatch):
    files = {name: tmp_path / name for name in cycle.MEMBERS}
    for path in files.values():
        path.mkdir()
    release = "a" * 40
    configuration = files["configuration"]
    (configuration / "domains.yaml").write_text("domains: []\n")
    (configuration / "paperless.compose.private.env").write_text("FIXTURE_ONLY=1\n")
    (configuration / "airflow-deployment.json").write_text(json.dumps({"project_id": "pdkp", "commit_sha": release}))
    key = tmp_path / "key"
    key.write_text("0" * 64)
    key.chmod(0o600)
    monkeypatch.setenv("PDKP_FIXTURE_DSN", "synthetic-only")
    manifest = {"release": release, "files": {name: str(path) for name, path in files.items()},
                "maintenance": {"environment": "dev"},
                "databases": dict.fromkeys(cycle.REQUIRED_RELATIONS, "PDKP_FIXTURE_DSN"), "services": {}}
    services = {}
    for number, role in enumerate(cycle.SERVICES, 1):
        manifest["services"][role] = {"name": f"fixture-{role}", "project": "fixture",
                                      "image_id": "sha256:" + "1" * 64}
        services[role] = {"Id": str(number) * 64, "State": {"Status": "running", "Running": True,
                                                           "Health": {"Status": "healthy"}},
                          "Mounts": [{"Source": str(files[member]), "Destination": target}
                                     for member, target in cycle.MOUNTS.get(role, {}).items()]}

    events = []
    archive = tmp_path / "fixture.enc"
    archive.write_bytes(b"synthetic archive")

    def maintenance(action, operation_id):
        events.append(action)
        return {"operation_id": operation_id}

    def inspect(role, settings, identifier=None):
        service = services[role]
        if identifier is not None and identifier != service["Id"]:
            raise ValueError("replacement detected")
        return service

    def native(*args, **kwargs):
        if args[:2] == ("exec", services["paperless"]["Id"]):
            events.append("drain")
            return json.dumps({"counts": {"active": 0, "reserved": 0, "scheduled": 0}, "broker_run": "a" * 40})
        if args[:2] == ("exec", services["broker"]["Id"]):
            events.append("queue")
            return "0"
        if args[0] in ("stop", "start"):
            role = next(role for role, service in services.items() if service["Id"] == args[-1])
            events.append(f"{args[0]}:{role}")
            state = services[role]["State"]
            state.update(Status="exited" if args[0] == "stop" else "running", Running=args[0] == "start",
                         ExitCode=0, OOMKilled=False)
            return ""
        raise AssertionError(args)

    def capture(output, encryption_key, databases, files, *, release, quiesced, verify_maintenance):
        assert output == tmp_path / "out" and encryption_key == key and quiesced
        assert set(databases.values()) == {"synthetic-only"}
        assert verify_maintenance() == verify_maintenance()
        events.append("capture")
        return archive

    monkeypatch.setattr(cycle, "inspect_service", inspect)
    monkeypatch.setattr(cycle, "docker", native)
    monkeypatch.setattr(cycle, "broker_run", lambda _: "a" * 40)
    monkeypatch.setattr(cycle, "capture", capture)
    monkeypatch.setattr(cycle, "verify_airflow_state", lambda *_: ("fixture-worker", {}))
    journal = tmp_path / "journal.json"
    return manifest, services, events, journal, maintenance, {"output": tmp_path / "out", "key": key}


def test_backup_stops_only_reviewed_services_and_releases_airflow_after_readiness(operation):
    manifest, services, events, journal, maintenance, args = operation
    result = cycle.run_cycle(manifest, journal, maintenance, **args)
    assert result["status"] == "CAPTURE_VERIFIED_AND_SERVICES_RESUMED"
    assert result["name"] == "fixture.enc"
    assert events == ["enter", "stop:api", "stop:mcp", "drain", "stop:paperless", "queue", "stop:broker",
                      "check", "check", "capture", "start:broker", "start:paperless", "start:api", "start:mcp", "leave"]
    record = json.loads(journal.read_text())
    assert record["released"] and record["environment"] == "dev" and record["release"] == manifest["release"]
    assert all(cycle.ready(service) for service in services.values())
    assert cycle.run_cycle(manifest, journal, maintenance, recover=True) == {"status": "NO_PENDING_BACKUP"}


@pytest.mark.parametrize("already_copied", [False, True])
def test_next_capture_preserves_archives_waiting_for_the_independent_copy(operation, already_copied):
    manifest, services, events, journal, maintenance, args = operation
    older = {"name": "pdkp-20261212T031500123456Z.enc", "sha256": "d" * 64}
    previous = {"name": "pdkp-20261213T031500123456Z.enc", "sha256": "e" * 64}
    state = {"released": True, "archive": previous, "pending_copies": [older]}
    if already_copied:
        state["independent_copy"] = {"status": "COPY_VERIFIED", "archive": previous["name"],
                                     "sha256": previous["sha256"], "filesystem_uuid": "fixture"}
    journal.write_text(json.dumps(state))

    cycle.run_cycle(manifest, journal, maintenance, **args)

    record = json.loads(journal.read_text())
    assert record["archive"]["name"] == "fixture.enc"
    assert record["pending_copies"] == ([older] if already_copied else [older, previous])
    assert record["released"] and events[-1] == "leave"
    assert all(cycle.ready(service) for service in services.values())


def test_unverified_worker_state_never_opens_the_backup_window(operation, monkeypatch):
    manifest, services, events, journal, maintenance, args = operation
    absent = Mock(side_effect=ValueError("worker volumes unavailable"))
    monkeypatch.setattr(cycle, "verify_airflow_state", absent)
    with pytest.raises(ValueError, match="worker volumes unavailable"):
        cycle.run_cycle(manifest, journal, maintenance, **args)
    assert not events and not journal.exists()
    assert all(cycle.ready(service) for service in services.values())


def test_worker_replacement_aborts_capture_and_recovers_services(operation, monkeypatch):
    manifest, services, events, journal, maintenance, args = operation
    binding = Mock(side_effect=[("first-worker", {}), ("replacement-worker", {})])
    monkeypatch.setattr(cycle, "verify_airflow_state", binding)
    with pytest.raises(RuntimeError, match="volumes changed"):
        cycle.run_cycle(manifest, journal, maintenance, **args)
    assert "capture" not in events and events[-1] == "leave"
    assert "archive" not in json.loads(journal.read_text())
    assert all(cycle.ready(service) for service in services.values())


def test_staging_reads_only_verified_unreadable_mounts(tmp_path, monkeypatch):
    volume = tmp_path / "protected-volume"
    config = tmp_path / "configuration"
    config.mkdir()
    files = {"airflow_drive_state": volume, "configuration": config}
    quiesced = Mock()

    def copy(action, source, destination, *, timeout):
        assert quiesced.called
        assert (action, source) == ("cp", "verified-worker:/opt/state/.")
        Path(destination, "checkpoint").write_text("staged state")

    monkeypatch.setattr(cycle, "docker", copy)
    with pytest.raises(ValueError, match="no verified container mount"):
        with cycle.staged_volume_files(tmp_path, files, {}, quiesced):
            pytest.fail("An unbound source was accepted")
    assert not quiesced.called
    with cycle.staged_volume_files(tmp_path, files, {"airflow_drive_state": ("verified-worker", "/opt/state")},
                                   quiesced) as staged:
        assert staged["configuration"] == config
        copied = staged["airflow_drive_state"]
        assert (copied / "checkpoint").read_text() == "staged state"
    assert not copied.exists()


def test_state_capture_uses_effective_manager_volume_mounts(tmp_path, monkeypatch):
    checkout = tmp_path / "manager"
    state = checkout / ".local/environments/prd"
    release = "a" * 40
    compose, service = "fixture-airflow-production", "worker-pdkp"
    image, container = "sha256:" + "b" * 64, "c" * 64

    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    write(checkout / "policies/environments.json", {"environments": {"prd": {
        "compose_project": compose, "manifest_environments": ["production"],
    }}})
    contracts = Path(__file__).resolve().parents[1] / "airflow/contracts/access"
    files, entries, configured, volumes, mounted = {}, [], [], {}, []
    for member, contract in cycle.AIRFLOW_STATE_VOLUMES.items():
        access = yaml.safe_load((contracts / f"{contract}.yml").read_text())["access"]
        target = access["mount_path"]
        name = f"{compose}_{contract}"
        entries.append({"id": contract, "kind": "access", "project_id": "pdkp", "commit": release,
                        "environment": "production", "request": {"access": access}})
        files[member] = tmp_path / member
        files[member].mkdir()
        configured.append({"type": "volume", "source": contract, "target": target, "read_only": False})
        volumes[contract] = {"name": name}
        mounted.append({"Type": "volume", "Name": name, "Destination": target, "RW": True,
                        "Source": str(files[member])})
    receipt = {"status": "PASS", "projects": [{"id": "pdkp", "enabled": True, "environment": "production",
                                                "commit": release, "resource_envelopes": entries}],
               "worker_images": {service: image}}
    write(state / "deployments/current.json", receipt)
    write(state / "generated/workloads.json", {"services": {service: {"volumes": configured}}, "volumes": volumes})
    worker = {"Id": container, "Image": image, "State": {"Running": True}, "Mounts": mounted,
              "Config": {"Labels": {"com.docker.compose.project": compose, "com.docker.compose.service": service}}}

    def docker(*args):
        if args[0] == "ps":
            assert args[-3:] == (f"label=com.docker.compose.project={compose}", "--filter",
                                 f"label=com.docker.compose.service={service}")
            return container
        assert args == ("inspect", "--type", "container", container)
        return json.dumps([worker])

    monkeypatch.setattr(cycle, "docker", docker)
    settings = {"environment": "prd", "manager_checkout": str(checkout)}
    bound_id, bound_volumes = cycle.verify_airflow_state(settings, release, files)
    assert bound_id == container and bound_volumes.keys() == files.keys()
    with pytest.raises(ValueError, match="effective PDKP release"):
        cycle.verify_airflow_state(settings, "f" * 40, files)
    with monkeypatch.context() as change:
        change.setitem(mounted[0], "Source", str(files["airflow_home_index_state"]))
        with pytest.raises(ValueError, match="live Airflow volume for airflow_drive_state"):
            cycle.verify_airflow_state(settings, release, files)
    with monkeypatch.context() as change:
        change.setitem(worker, "Image", "sha256:" + "d" * 64)
        with pytest.raises(ValueError, match="effective deployment receipt"):
            cycle.verify_airflow_state(settings, release, files)
    entries[0]["environment"] = "development"
    write(state / "deployments/current.json", receipt)
    with pytest.raises(ValueError, match="missing approved PDKP state volumes"):
        cycle.verify_airflow_state(settings, release, files)


def test_late_broker_job_refuses_backup_and_resumes_only_services_touched(operation, monkeypatch):
    manifest, services, events, journal, maintenance, args = operation
    native = cycle.docker

    def late_queue(*args, **kwargs):
        if args[:2] == ("exec", services["broker"]["Id"]):
            return "1"
        return native(*args, **kwargs)

    monkeypatch.setattr(cycle, "docker", late_queue)
    with pytest.raises(RuntimeError, match="queued work changed"):
        cycle.run_cycle(manifest, journal, maintenance, **args)
    assert "capture" not in events and "stop:broker" not in events and "start:broker" not in events
    assert events[-4:] == ["start:paperless", "start:api", "start:mcp", "leave"]


def test_interrupted_stop_is_reconciled_before_restarting_and_releasing(operation, monkeypatch):
    manifest, services, events, journal, maintenance, args = operation
    native = cycle.docker
    attempt = Mock(side_effect=[TimeoutExpired("stop", 1), None])

    def interrupted(*args, **kwargs):
        if args[0] == "stop" and args[-1] == services["api"]["Id"]:
            attempt()
        return native(*args, **kwargs)

    monkeypatch.setattr(cycle, "docker", interrupted)
    with pytest.raises(TimeoutExpired):
        cycle.run_cycle(manifest, journal, maintenance, **args)
    assert events == ["enter", "stop:api", "start:api", "leave"]
    assert attempt.call_count == 2
    assert json.loads(journal.read_text())["released"]


def test_changed_container_requires_recovery_before_airflow_can_resume(operation, monkeypatch):
    manifest, services, events, journal, maintenance, args = operation
    inspect = cycle.inspect_service
    original = services["broker"]["Id"]

    def replace_in_capture(*args, **kwargs):
        services["broker"]["Id"] = "9" * 64
        kwargs["verify_maintenance"]()

    monkeypatch.setattr(cycle, "capture", replace_in_capture)
    with pytest.raises(ValueError, match="replacement"):
        cycle.run_cycle(manifest, journal, maintenance, **args)
    assert "leave" not in events
    assert not json.loads(journal.read_text())["released"]
    with pytest.raises(ValueError, match="manifest recorded"):
        cycle.run_cycle(manifest | {"release": "b" * 40}, journal, maintenance, recover=True)
    services["broker"]["Id"] = original
    monkeypatch.setattr(cycle, "inspect_service", inspect)
    assert cycle.run_cycle(manifest, journal, maintenance, recover=True)["status"] == "SERVICES_AND_AIRFLOW_RESUMED"
    assert events[-1] == "leave"


def test_failed_airflow_admission_keeps_application_running(operation):
    manifest, _, events, journal, _, args = operation

    def refused(action, operation_id):
        events.append(action)
        if action == "enter":
            raise RuntimeError("active runs")

    with pytest.raises(RuntimeError, match="active runs"):
        cycle.run_cycle(manifest, journal, refused, **args)
    assert events == ["enter", "leave"]
    assert json.loads(journal.read_text())["released"]


def test_offsite_copy_selects_only_the_archive_from_a_completed_window(tmp_path):
    journal = tmp_path / "journal.json"
    output = tmp_path / "encrypted"
    receipt = {"name": "pdkp-20261214T031500000001Z.enc", "sha256": "a" * 64}
    journal.write_text(json.dumps({"released": False, "archive": receipt}))
    with pytest.raises(ValueError, match="confirmed service recovery"):
        cycle.completed_archive(journal, output)
    journal.write_text(json.dumps({"released": True, "archive": receipt | {"name": "../other.enc"}}))
    with pytest.raises(ValueError, match="verified capture"):
        cycle.completed_archive(journal, output)
    journal.write_text(json.dumps({"released": True, "archive": receipt}))
    assert cycle.completed_archive(journal, output) == (output / receipt["name"], receipt["sha256"])
