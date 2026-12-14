"""Round-trip a synthetic PDF and its ACL through native Paperless instances."""

import base64
import hashlib
import json
import os
import subprocess
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg
import pytest
import yaml
from psycopg import sql
from reportlab.pdfgen import canvas
from test_airflow_recovery_postgres import RELEASE, command, db_at

from knowledge.airflow_backup_cycle import completed_archive, run_cycle, wait_ready
from knowledge.airflow_recovery import AIRFLOW_STATE_VOLUMES, MEMBERS, REQUIRED_RELATIONS, restore
from knowledge.airflow_recovery import BROKER as BROKER_MEMBER
from knowledge.backup import copy_offsite, file_digest

pytestmark = [pytest.mark.integration, pytest.mark.skipif(
    os.environ.get("PDKP_RECOVERY_FIXTURE") != "yes" or "PDKP_RECOVERY_PAPERLESS_IMAGE" not in os.environ,
    reason="Requires the paired disposable PostgreSQL/Paperless fixture",
)]

BROKER = "sha256:d827e7f7552cdee40cc7482dbae9da020f42bc47669af6f71182a4ef76a22773"
APP_ROLE = "pdkp_dr_native_paperless_app"
ADMIN = "fixture_archive_admin"
PASSWORD = "synthetic-paperless-recovery-only"
PDF_TEXT = "PDKP RESTORE FIXTURE 43192"
COMPOSE_LABELS = ("--label", "com.docker.compose.project=pdkp-recovery-fixture")
HEALTH_TIMING = ("--health-interval", "1s", "--health-timeout", "3s", "--health-retries", "30")
HTTP = """
import base64, json, sys
import requests
packet = json.load(sys.stdin)
method, path = packet['method'], packet['path']
headers = {'Accept':'application/json; version=10'}
if packet['token']:
    headers['Authorization'] = 'Token ' + packet['token']
session = requests.Session()
session.trust_env = False
if 'file' in packet:
    document = ('fixture.pdf', base64.b64decode(packet['file']), 'application/pdf')
    response = session.request(method, 'http://127.0.0.1:8000' + path, headers=headers,
                               files={'document':document}, data=packet['data'], timeout=10)
else:
    response = session.request(method, 'http://127.0.0.1:8000' + path, headers=headers,
                               json=packet['data'], timeout=10)
media = response.headers.get('Content-Type', '')
body = response.json() if media.startswith('application/json') else base64.b64encode(response.content).decode()
print(json.dumps([response.status_code, body]))
"""


def docker(*args, input=None, check=True):
    return subprocess.run(["docker", *args], input=input, text=True, capture_output=True, check=check, timeout=100)


@contextmanager
def container(network_owner, image, *arguments, settings=()):
    network = f"container:{network_owner}" if network_owner else "none"
    cid = docker("run", "--pull", "never", "--detach", "--network", network,
                 "--label", "pdkp.scope=disposable-restore-test", *settings, image, *arguments).stdout.strip()
    try:
        yield cid
    finally:
        docker("rm", "--force", "--volumes", cid)


def request(cid, method, path, *, token=None, data=None, upload=None, expected=200):
    packet = {"method": method, "path": path, "token": token, "data": data}
    if upload is not None:
        packet["file"] = base64.b64encode(upload).decode()
    output = docker("exec", "-i", cid, "python", "-B", "-c", HTTP, input=json.dumps(packet))
    status, body = json.loads(output.stdout)
    assert status == expected, (method, path, status)
    return body


def wait_for_paperless(cid):
    for _ in range(55):
        probe = docker("exec", cid, "curl", "--silent", "--output", "/dev/null", "--write-out", "%{http_code}",
                       "http://127.0.0.1:8000/accounts/login/", check=False)
        if probe.returncode == 0 and probe.stdout == "200":
            return
        if docker("inspect", "--format", "{{.State.Running}}", cid).stdout.strip() == "false":
            break
        time.sleep(1)
    pytest.fail("Disposable Paperless did not become ready:\n" + docker("logs", "--tail", "20", cid).stderr[-2200:])


@contextmanager
def paperless(network_owner, database, files, config, *, bootstrap=False):
    mounts = [argument for name in ("media", "data", "consume", "export") for argument in (
        "--volume", f"{files['paperless_' + name]}:/usr/src/paperless/{name}:Z",
    )]
    settings = ["--tmpfs", "/tmp:rw,nosuid,size=256m", *mounts, "--env-file", str(config), *COMPOSE_LABELS, *HEALTH_TIMING,
                "--label", "com.docker.compose.service=paperless", "--health-cmd",
                "curl --fail --silent --output /dev/null http://127.0.0.1:8000/accounts/login/",
                "-e", "PAPERLESS_DBHOST=127.0.0.1", "-e", f"PAPERLESS_DBNAME={database}",
                "-e", f"PAPERLESS_DBUSER={APP_ROLE}", "-e", "PAPERLESS_REDIS=redis://127.0.0.1:6379",
                "-e", "PAPERLESS_TASK_WORKERS=1", "-e", "PAPERLESS_THREADS_PER_WORKER=1",
                "-e", "PAPERLESS_WEBSERVER_WORKERS=1", "-e", "PAPERLESS_CONSUMER_POLLING=5"]
    if bootstrap:
        settings.extend(("-e", f"PAPERLESS_ADMIN_USER={ADMIN}", "-e", f"PAPERLESS_ADMIN_PASSWORD={PASSWORD}"))
    broker_mount = f"{files[BROKER_MEMBER]}:/data:Z"
    with (container(network_owner, BROKER, "valkey-server", "--bind", "127.0.0.1", "--save", "",
                    "--appendonly", "yes", "--aof-load-truncated", "no", "--dir", "/data",
                    settings=("--user", f"{os.getuid()}:{os.getgid()}", "--volume", broker_mount,
                              *COMPOSE_LABELS, *HEALTH_TIMING, "--label", "com.docker.compose.service=broker",
                              "--health-cmd", "valkey-cli ping")) as broker,
          container(network_owner, os.environ["PDKP_RECOVERY_PAPERLESS_IMAGE"], settings=settings) as instance):
        wait_for_paperless(instance)
        yield instance, broker


def token(cid, username):
    return request(cid, "POST", "/api/token/", data={"username": username, "password": PASSWORD})["token"]


def imported_document(cid, admin, original):
    task = request(cid, "POST", "/api/documents/post_document/", token=admin,
                   data={"title": "Synthetic recovery proof"}, upload=original)
    for _ in range(65):
        rows = request(cid, "GET", f"/api/tasks/?task_id={task}", token=admin)["results"]
        if rows and rows[0]["status"].lower() == "success":
            return rows[0]["result_data"]["document_id"]
        if rows and rows[0]["status"].lower() == "failure":
            pytest.fail("Paperless rejected the synthetic import")
        time.sleep(1)
    pytest.fail("Paperless did not finish consuming the synthetic document")


def check_document(cid, identifier, reader, outsider, original):
    details = request(cid, "GET", f"/api/documents/{identifier}/", token=reader)
    assert PDF_TEXT in details["content"]
    path = f"/api/documents/{identifier}/download/"
    original_response = request(cid, "GET", path + "?original=true", token=reader)
    assert base64.b64decode(original_response) == original
    archived = base64.b64decode(request(cid, "GET", path, token=reader))
    assert archived.startswith(b"%PDF")
    metadata = request(cid, "GET", f"/api/documents/{identifier}/metadata/", token=reader)
    assert metadata["has_archive_version"] is True
    assert request(cid, "GET", "/api/documents/", token=outsider)["count"] == 0
    request(cid, "GET", path + "?original=true", token=outsider, expected=403)
    return hashlib.sha256(archived).hexdigest()


@contextmanager
def writer_fixture(network, role):
    with container(network, BROKER, "-c", 'trap "exit 0" TERM; while :; do sleep 1; done',
                   settings=("--entrypoint", "/bin/sh", *COMPOSE_LABELS, *HEALTH_TIMING,
                             "--label", f"com.docker.compose.service={role}", "--health-cmd", "true")) as writer:
        yield writer


@contextmanager
def airflow_state_fixture(tmp_path):
    checkout = tmp_path / "manager"
    manager_state = checkout / ".local"
    compose, service = f"pdkp-backup-fixture-{uuid4().hex[:12]}", "worker-pdkp"
    contracts = Path(__file__).resolve().parents[1] / "airflow/contracts/access"
    requests, mounts, volumes, mount_options = [], [], {}, []

    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))

    with ExitStack() as cleanup:
        for contract in AIRFLOW_STATE_VOLUMES.values():
            access = yaml.safe_load((contracts / f"{contract}.yml").read_text())["access"]
            name, target = f"{compose}_{contract}", access["mount_path"]
            docker("volume", "create", "--label", f"pdkp.scope={compose}", name)
            cleanup.callback(docker, "volume", "rm", name)
            mount_options.extend(("--mount", f"type=volume,source={name},destination={target},volume-nocopy"))
            volumes[contract] = {"name": name}
            mounts.append({"type": "volume", "source": contract, "target": target, "read_only": False})
            requests.append({"id": contract, "kind": "access", "project_id": "pdkp", "commit": RELEASE,
                             "environment": "development", "request": {"access": access}})
        worker = cleanup.enter_context(container(None, BROKER, "-c", "exec sleep 360", settings=(
            "--read-only", "--entrypoint", "/bin/sh", "--label", f"com.docker.compose.project={compose}",
            "--label", f"com.docker.compose.service={service}", *mount_options,
        )))
        live, = json.loads(docker("inspect", worker).stdout)
        sources = {mount["Name"]: Path(mount["Source"]) for mount in live["Mounts"]}
        files = {}
        for member, contract in AIRFLOW_STATE_VOLUMES.items():
            target = next(mount["target"] for mount in mounts if mount["source"] == contract)
            docker("exec", worker, "/bin/sh", "-ec", 'printf "%s" "$1" > "$2/checkpoint"',
                   "fixture", member, target)
            files[member] = sources[volumes[contract]["name"]]
        write(checkout / "policies/environments.json", {"environments": {"dev": {
            "compose_project": compose, "manifest_environments": ["development"],
        }}})
        write(manager_state / "deployments/current.json", {"status": "PASS", "projects": [{
            "id": "pdkp", "enabled": True, "environment": "development", "commit": RELEASE,
            "resource_envelopes": requests,
        }], "worker_images": {service: live["Image"]}})
        write(manager_state / "generated/workloads.json", {"services": {service: {"volumes": mounts}}, "volumes": volumes})
        yield {"manager_checkout": str(checkout), "environment": "dev"}, files


def exercise_cycle(tmp_path, source, slots, files, key, containers, maintenance, monkeypatch):
    services = {}
    for role, identifier in containers.items():
        service, = json.loads(docker("inspect", identifier).stdout)
        services[role] = {"name": service["Name"].removeprefix("/"), "image_id": service["Image"],
                          "project": "pdkp-recovery-fixture"}
        wait_ready(role, services[role], identifier)
    databases = {slot: f"PDKP_FIXTURE_CYCLE_{slot.upper()}" for slot in slots}
    for slot, variable in databases.items():
        monkeypatch.setenv(variable, db_at(source, slots[slot]))
    manifest = {"release": RELEASE, "databases": databases,
                "files": {name: str(path) for name, path in files.items()}, "services": services,
                "maintenance": maintenance}
    events = []

    def platform(action, operation_id):
        events.append((action, operation_id))
        return {"project_id": "pdkp", "environment": "dev", "release": RELEASE,
                "operation_id": operation_id, "window_id": "c" * 32}

    journal, output = tmp_path / "coordinated.json", tmp_path / "coordinated"
    result = run_cycle(manifest, journal, platform, output=output, key=key)
    assert result["status"] == "CAPTURE_VERIFIED_AND_SERVICES_RESUMED"
    archive, digest = completed_archive(journal, output)
    assert archive.name == result["name"] and file_digest(archive) == digest
    checks = 2 if all(os.access(files[name], os.R_OK | os.X_OK) for name in AIRFLOW_STATE_VOLUMES) else 3
    assert [action for action, _ in events] == ["enter", *(["check"] * checks), "leave"]
    assert len({operation_id for _, operation_id in events}) == 1
    assert list(output.iterdir()) == [archive]
    return archive, digest


def test_native_paperless_restore_preserves_pdf_and_object_acl(tmp_path, monkeypatch):
    source = os.environ["PDKP_RECOVERY_SOURCE_DSN"]
    target = os.environ["PDKP_RECOVERY_TARGET_DSN"]
    cluster, = command(target, "SELECT system_identifier::text FROM pg_catalog.pg_control_system()")[0]
    slots = {name: f"pdkp_dr_native_{name}" for name in REQUIRED_RELATIONS}
    slots["drive_archive"] = slots["drive_raw"]
    db_name = slots["paperless"]
    for dsn in (source, target):
        command(dsn, sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(APP_ROLE)))
    with psycopg.connect(source, autocommit=True) as admin:
        for name in sorted(set(slots.values())):
            if name == db_name:
                admin.execute(sql.SQL("CREATE DATABASE {} OWNER {}").format(sql.Identifier(name), sql.Identifier(APP_ROLE)))
                admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
            else:
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    for slot, needed in REQUIRED_RELATIONS.items():
        if slot == "paperless":
            continue
        for schema, name in sorted(needed):
            command(db_at(source, slots[slot]), sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(schema)))
            command(db_at(source, slots[slot]), sql.SQL("CREATE TABLE {} (fixture_id int)").format(sql.Identifier(schema, name)))

    files = {name: tmp_path / name for name in MEMBERS}
    for path in files.values():
        path.mkdir(mode=0o700)
    configuration = files["configuration"]
    (configuration / "domains.yaml").write_text("domains: []\n")
    (configuration / "airflow-deployment.json").write_text(json.dumps({"project_id": "pdkp", "commit_sha": RELEASE}))
    config = configuration / "paperless.compose.private.env"
    config.write_text("PAPERLESS_SECRET_KEY=disposable-synthetic-recovery-fixture-only\n"
                      "PAPERLESS_OCR_LANGUAGE=eng\nPAPERLESS_ARCHIVE_FILE_GENERATION=always\n")
    file = tmp_path / "fixture.pdf"
    pdf = canvas.Canvas(str(file))
    pdf.drawString(40, 750, PDF_TEXT)
    pdf.save()
    original = file.read_bytes()
    key = tmp_path / "fixture-key"
    key.write_text(os.urandom(32).hex())
    key.chmod(0o600)

    with paperless(os.environ["PDKP_RECOVERY_SOURCE_CONTAINER"], db_name, files, config, bootstrap=True) as (
        instance, broker,
    ):
        admin = token(instance, ADMIN)
        reader, outsider = "fixture_reader", "fixture_outsider"
        accounts = {}
        for name in (reader, outsider):
            accounts[name] = request(instance, "POST", "/api/users/", token=admin, expected=201,
                                     data={"username": name, "password": PASSWORD, "is_active": True,
                                           "is_staff": False, "is_superuser": False,
                                           "user_permissions": ["view_document"]})["id"]
        identifier = imported_document(instance, admin, original)
        request(instance, "PATCH", f"/api/documents/{identifier}/", token=admin,
                data={"set_permissions": {"view": {"users": [accounts[reader]], "groups": []},
                                          "change": {"users": [], "groups": []}}})
        reader_token, outsider_token = token(instance, reader), token(instance, outsider)
        archive_digest = check_document(instance, identifier, reader_token, outsider_token, original)
        docker("exec", broker, "valkey-cli", "SET", "pdkp_fixture_checkpoint", "synthetic-checkpoint")
        network = os.environ["PDKP_RECOVERY_SOURCE_CONTAINER"]
        with (writer_fixture(network, "api") as api, writer_fixture(network, "mcp") as mcp,
              airflow_state_fixture(tmp_path) as (maintenance, airflow_files)):
            backup, digest = exercise_cycle(tmp_path, source, slots, files | airflow_files, key,
                                            {"paperless": instance, "broker": broker, "api": api, "mcp": mcp},
                                            maintenance, monkeypatch)
            assert check_document(instance, identifier, reader_token, outsider_token, original) == archive_digest
    restored = tmp_path / "restore"
    with TemporaryDirectory(prefix="pdkp-paperless-independent-", dir="/dev/shm") as separate:
        copy = copy_offsite(backup, Path(separate), expected_sha256=digest)
        assert copy.stat().st_dev != backup.stat().st_dev and file_digest(copy) == digest
        assert set(restore(copy, key, restored, target, target_cluster=cluster, release=RELEASE)) == set(slots.values())
    for member in AIRFLOW_STATE_VOLUMES:
        assert (restored / member / "checkpoint").read_text() == member
    assert command(target, sql.SQL("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname={}").format(
        sql.Literal(db_name))) == [(APP_ROLE,)]
    with paperless(os.environ["PDKP_RECOVERY_TARGET_CONTAINER"], db_name,
                   {name: restored / name for name in MEMBERS},
                   restored / "configuration/paperless.compose.private.env") as (instance, broker):
        assert check_document(instance, identifier, reader_token, outsider_token, original) == archive_digest
        assert docker("exec", broker, "valkey-cli", "GET", "pdkp_fixture_checkpoint").stdout.strip() == "synthetic-checkpoint"
