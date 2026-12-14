import json

import pytest

from scripts import promote_airflow_application as promotion

RELEASE = "a" * 40
IMAGE = "sha256:" + "b" * 64
PRIOR = "sha256:" + "c" * 64


def services(image, *, running=True, suffix="before"):
    return {role: {"id": f"{role}-{suffix}", "image": image, "running": running, "ready": running}
            for role in promotion.SERVICES}


@pytest.fixture
def operation(tmp_path, monkeypatch):
    prod = tmp_path / "local/production"
    prod.mkdir(parents=True, mode=0o700)
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "candidate.json").write_text("{}")
    manifest = {"release": RELEASE, "image": IMAGE, "maintenance": {"environment": "prd"},
                "backup_journal": str(prod / "backup.json"), "candidate_directory": str(candidate)}
    deploy = tmp_path / "deploy"
    deploy.mkdir()
    (deploy / promotion.AIRFLOW_COMPOSE).touch()
    window = {"window_id": "active-window"}
    monkeypatch.setattr(promotion, "ROOT", tmp_path)
    monkeypatch.setattr(promotion, "verify", lambda _, *, require_airflow: {"commit": RELEASE, "image_id": IMAGE})
    monkeypatch.setattr(promotion, "check_airflow_maintenance", lambda *_: dict(window))
    monkeypatch.setattr(promotion, "inputs", lambda *_: {"reviewed": "sha256"})
    monkeypatch.setattr(promotion, "inspect_image", lambda image: {
        "Entrypoint": promotion.ENTRYPOINT,
        "Labels": {"org.opencontainers.image.revision": RELEASE}})
    return manifest, prod / "operation.json", window


def test_promotes_only_http_services_when_they_were_absent(operation, monkeypatch):
    manifest, path, _ = operation
    observed = {}
    checks = []
    monkeypatch.setattr(promotion, "container_states", lambda: observed.copy())
    monkeypatch.setattr(promotion, "docker", lambda *arguments, **_kwargs: checks.append(arguments))

    def compose(directory, image, *arguments):
        assert json.loads(path.read_text())["status"] == "INTENT"
        assert directory == path.parent and image == IMAGE
        assert arguments[-2:] == ("api", "mcp") and "--no-deps" in arguments
        assert "--remove-orphans" not in arguments and "--no-build" in arguments
        observed.update(services(image, suffix="promoted"))

    monkeypatch.setattr(promotion, "compose", compose)
    assert promotion.promote(manifest, path) == "SERVICES_HEALTHY"
    result = json.loads(path.read_text())
    assert result["before"] == {} and result["after"] == observed
    assert promotion.promote(manifest, path) == "SERVICES_HEALTHY"
    assert json.loads(path.read_text()) == result
    assert checks == [("exec", "api-promoted", "python", "-m", "knowledge.serving", "check-index")] * 2


def test_rolls_back_partial_first_start_without_starting_another_service(operation, monkeypatch):
    manifest, path, _ = operation
    observed = {}
    monkeypatch.setattr(promotion, "container_states", lambda: observed.copy())

    def compose(*_):
        observed["api"] = services(IMAGE, suffix="candidate")["api"]
        raise RuntimeError("MCP could not start")

    def docker(*arguments, **_):
        assert arguments == ("stop", "--time", "30", "api-candidate")
        observed.update(api=observed["api"] | {"running": False, "ready": False})

    monkeypatch.setattr(promotion, "compose", compose)
    monkeypatch.setattr(promotion, "docker", docker)
    with pytest.raises(RuntimeError, match="MCP could not start"):
        promotion.promote(manifest, path)
    assert json.loads(path.read_text())["status"] == "ROLLED_BACK"
    assert not observed["api"]["running"]


def test_rolls_back_a_healthy_http_start_if_the_airflow_index_is_unreadable(operation, monkeypatch):
    manifest, path, _ = operation
    observed = {}
    monkeypatch.setattr(promotion, "container_states", lambda: observed.copy())
    monkeypatch.setattr(promotion, "compose", lambda *_: observed.update(services(IMAGE, suffix="candidate")))

    def docker(*arguments, **_):
        if arguments[0] == "exec":
            assert arguments[-1] == "check-index"
            raise RuntimeError("Serving identity cannot read the index")
        assert arguments == ("stop", "--time", "30", "api-candidate", "mcp-candidate")
        observed.update(services(IMAGE, running=False, suffix="candidate"))

    monkeypatch.setattr(promotion, "docker", docker)
    with pytest.raises(RuntimeError, match="cannot read the index"):
        promotion.promote(manifest, path)
    assert json.loads(path.read_text())["status"] == "ROLLED_BACK"
    assert not any(state["running"] for state in observed.values())


def test_resumes_interrupted_rollback_in_a_renewed_window(operation, monkeypatch):
    manifest, path, window = operation
    observed = services(PRIOR)
    monkeypatch.setattr(promotion, "container_states", lambda: observed.copy())
    start_attempts = 0

    def compose(_, image, *arguments):
        nonlocal start_attempts
        if image == IMAGE:
            observed.update(services(IMAGE, running=False, suffix="candidate"))
            raise RuntimeError("The candidate was unhealthy")
        assert image == PRIOR
        if arguments[0] == "up":
            assert "--no-start" in arguments
            observed.update(services(PRIOR, running=False, suffix="restored"))
        else:
            start_attempts += 1
            assert arguments[0] == "start" and arguments[-2:] == ("api", "mcp")
            if start_attempts == 1:
                raise RuntimeError("Interrupted while starting the prior image")
            observed.update(services(PRIOR, suffix="restored"))

    monkeypatch.setattr(promotion, "compose", compose)
    with pytest.raises(RuntimeError, match="Interrupted"):
        promotion.promote(manifest, path)
    assert json.loads(path.read_text())["status"] == "ROLLING_BACK"
    window["window_id"] = "renewed-window"
    assert promotion.promote(manifest, path, recover=True) == "ROLLED_BACK"
    assert json.loads(path.read_text())["recovery_window_id"] == "renewed-window"


def test_requires_native_image_revision_and_completed_backup(operation, monkeypatch):
    manifest, path, _ = operation
    backup = path.with_name("backup.json")
    backup.write_text(json.dumps({"released": False}))
    with pytest.raises(RuntimeError, match="interrupted application backup"):
        promotion.promote(manifest, path)
    backup.write_text(json.dumps({"released": True}))
    monkeypatch.setattr(promotion, "inspect_image", lambda _: {"Entrypoint": promotion.ENTRYPOINT, "Labels": {}})
    with pytest.raises(ValueError, match="reviewed HTTP image"):
        promotion.promote(manifest, path)
    assert not path.exists()


def test_refuses_a_ci_artifact_from_a_different_release(operation, monkeypatch):
    manifest, path, _ = operation
    monkeypatch.setattr(promotion, "verify", lambda *_, **__: {"commit": "d" * 40, "image_id": IMAGE})
    with pytest.raises(ValueError, match="reviewed CI artifact differs"):
        promotion.promote(manifest, path)
    assert not path.exists()


def test_retired_application_is_never_restarted(operation, monkeypatch):
    manifest, path, _ = operation
    observed = services(PRIOR)
    monkeypatch.setattr(promotion, "container_states", lambda: observed)
    monkeypatch.setattr(promotion, "inspect_image", lambda image: {
        "Entrypoint": promotion.ENTRYPOINT if image == IMAGE else ["python", "-m", "knowledge.cli"],
        "Labels": {"org.opencontainers.image.revision": RELEASE},
    })
    monkeypatch.setattr(promotion, "compose", lambda *_: pytest.fail("No service change after rejected review"))
    with pytest.raises(ValueError, match="installed image must be an Airflow release"):
        promotion.promote(manifest, path)
    assert not path.exists()


def test_paperless_services_can_share_the_project(monkeypatch):
    queries = []

    def docker(*arguments):
        queries.append(arguments)
        if "--all" not in arguments:
            return "paperless\nbroker\ntika\ngotenberg\n"
        return ""

    monkeypatch.setattr(promotion, "docker", docker)
    assert promotion.container_states() == {}
    assert [arguments[-1] for arguments in queries[1:]] == [
        "label=com.docker.compose.service=api", "label=com.docker.compose.service=mcp",
    ]


def test_unexpected_running_workload_blocks_promotion(monkeypatch):
    def docker(*arguments):
        assert arguments[0] == "ps"
        return "api\nmcp\nunreviewed-worker\n"

    monkeypatch.setattr(promotion, "docker", docker)
    with pytest.raises(RuntimeError, match="another running service"):
        promotion.container_states()
