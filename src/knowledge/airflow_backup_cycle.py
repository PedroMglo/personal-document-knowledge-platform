"""Run one backup window from the approved PDKP operations host."""

import fcntl
import hashlib
import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from uuid import uuid4

from .airflow_recovery import (
    AIRFLOW_STATE_VOLUMES,
    BROKER,
    MEMBERS,
    REQUIRED_RELATIONS,
    capture,
    check_configuration,
)
from .backup import file_digest, key_bytes

SERVICES = ("broker", "paperless", "api", "mcp")
MOUNTS = {
    "paperless": {f"paperless_{name}": f"/usr/src/paperless/{name}" for name in ("media", "data", "consume", "export")},
    "broker": {BROKER: "/data"},
}
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
HEX_ID = re.compile(r"[a-f0-9]{64}")
ARCHIVE_NAME = re.compile(r"pdkp-\d{8}T\d{12}Z\.enc")
BROKER_QUEUE_COUNT = """
local count = redis.call('HLEN', 'unacked')
local cursor = '0'
repeat
    local page = redis.call('SCAN', cursor, 'COUNT', 100)
    cursor = page[1]
    for _, key in ipairs(page[2]) do
        if redis.call('TYPE', key)['ok'] == 'list' then
            count = count + redis.call('LLEN', key)
        end
    end
until cursor == '0'
return count
"""
PAPERLESS_DRAIN = """
import json, os
from pathlib import Path
import django
import redis
from django.conf import settings

for name in ("PAPERLESS_SECRET_KEY", "PAPERLESS_DBPASS"):
    if name + "_FILE" in os.environ:
        os.environ[name] = Path(os.environ[name + "_FILE"]).read_text().strip()
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "paperless.settings")
django.setup()
from paperless.celery import app

worker = app.control.inspect(timeout=3)
counts = {}
for name in ("active", "reserved", "scheduled"):
    workers = getattr(worker, name)()
    if not workers:
        raise RuntimeError("Paperless workers did not confirm drainage")
    counts[name] = sum(len(items) for items in workers.values())
with redis.Redis.from_url(settings.CELERY_BROKER_URL) as broker:
    if broker.connection_pool.connection_kwargs.get("db", 0) != 0:
        raise RuntimeError("The reviewed Paperless broker must use database zero")
    identity = broker.info("server")["run_id"]
print(json.dumps({"counts": counts, "broker_run": identity}))
"""


def docker(*command, timeout=30):
    result = subprocess.run(
        ["docker", "--host", "unix:///var/run/docker.sock", *command],
        capture_output=True, check=True, text=True, timeout=timeout,
        env={"PATH": os.defpath, "LANG": "C.UTF-8"},
    )
    return result.stdout.strip()


def inspect_service(role, settings, identifier=None):
    name = settings["name"]
    if not NAME.fullmatch(name) or not NAME.fullmatch(settings["project"]):
        raise ValueError("Invalid reviewed Compose identity")
    state, = json.loads(docker("inspect", "--type", "container", identifier or name))
    labels = state["Config"]["Labels"] or {}
    if (state["Name"] != "/" + name or state["Image"] != settings["image_id"]
            or not HEX_ID.fullmatch(state["Id"]) or identifier not in (None, state["Id"])
            or labels.get("com.docker.compose.project") != settings["project"]
            or labels.get("com.docker.compose.service") != role):
        raise ValueError("The running Compose identity differs from the reviewed backup manifest")
    return state


def validate_mounts(role, service, files):
    for member, target in MOUNTS.get(role, {}).items():
        sources = [Path(mount["Source"]) for mount in service["Mounts"] if mount["Destination"] == target]
        if sources != [files[member]]:
            raise ValueError("The capture manifest does not describe the mounted Paperless volumes")


def airflow_state_binding(settings, release):
    checkout = Path(settings["manager_checkout"])
    environment = settings["environment"]
    if not checkout.is_absolute() or environment not in {"dev", "prd"}:
        raise ValueError("Use the approved Airflow-Management checkout and environment")
    state = checkout / (".local" if environment == "dev" else ".local/environments/prd")
    deployed = json.loads((state / "deployments/current.json").read_text())
    policy = json.loads((checkout / "policies/environments.json").read_text())["environments"][environment]
    compose = policy["compose_project"]
    projects = [project for project in deployed["projects"] if project["id"] == "pdkp"]
    if (deployed["status"] != "PASS" or len(projects) != 1 or projects[0]["commit"] != release
            or projects[0]["enabled"] is not True or projects[0]["environment"] not in policy["manifest_environments"]
            or not NAME.fullmatch(compose)):
        raise ValueError("The manager receipt does not identify this effective PDKP release")

    ids = set(AIRFLOW_STATE_VOLUMES.values())
    entries = [item for item in projects[0]["resource_envelopes"] if item["kind"] == "access" and item["id"] in ids]
    accesses = {item["id"]: item["request"]["access"] for item in entries}
    if (len(entries) != len(ids) or set(accesses) != ids or any(
        (item["project_id"], item["commit"], item["environment"]) != ("pdkp", release, projects[0]["environment"])
        or accesses[item["id"]]["type"] != "volume" or accesses[item["id"]]["mode"] != "rw" for item in entries
    )):
        raise ValueError("The deployment receipt is missing approved PDKP state volumes")
    targets = {member: accesses[access]["mount_path"] for member, access in AIRFLOW_STATE_VOLUMES.items()}
    workload = json.loads((state / "generated/workloads.json").read_text())
    workers = []
    for service, image in deployed["worker_images"].items():
        mounts = [mount for mount in workload["services"].get(service, {}).get("volumes", [])
                  if mount["target"] in targets.values()]
        if mounts:
            workers.append((service, image, mounts))
    if len(workers) != 1:
        raise ValueError("The PDKP state volumes must belong to one effective Airflow worker")
    service, image, configured = workers[0]
    mounts = {mount["target"]: mount for mount in configured}
    if (len(configured) != len(targets) or len(mounts) != len(targets) or set(mounts) != set(targets.values())
            or any(mount["type"] != "volume" or mount.get("read_only") is not False for mount in mounts.values())):
        raise ValueError("The manager workload is missing a writable PDKP state volume")
    volumes = {member: (target, workload["volumes"][mounts[target]["source"]]["name"])
               for member, target in targets.items()}
    names = {name for _, name in volumes.values()}
    if len(names) != len(volumes) or not all(name.startswith(compose + "_") for name in names):
        raise ValueError("The manager workload must use distinct volumes in the selected environment")
    return compose, service, image, volumes


def verify_airflow_state(settings, release, files):
    compose, service, image, volumes = airflow_state_binding(settings, release)
    ids = docker("ps", "--no-trunc", "--format", "{{.ID}}", "--filter", f"label=com.docker.compose.project={compose}",
                 "--filter", f"label=com.docker.compose.service={service}").splitlines()
    if len(ids) != 1 or not HEX_ID.fullmatch(ids[0]):
        raise ValueError("Exactly one running instance of the reviewed Airflow worker is required")
    worker, = json.loads(docker("inspect", "--type", "container", ids[0]))
    labels = worker["Config"]["Labels"] or {}
    if (worker["Id"] != ids[0] or worker["Image"] != image or worker["State"]["Running"] is not True
            or labels.get("com.docker.compose.project") != compose
            or labels.get("com.docker.compose.service") != service):
        raise ValueError("The Airflow worker differs from the effective deployment receipt")
    bound = {}
    for member, (target, name) in volumes.items():
        mounts = [mount for mount in worker["Mounts"] if mount["Destination"] == target]
        if (len(mounts) != 1 or mounts[0]["Type"] != "volume" or mounts[0].get("Name") != name
                or mounts[0]["RW"] is not True or Path(mounts[0]["Source"]) != files[member]):
            raise ValueError(f"The capture directory does not match the live Airflow volume for {member}")
        bound[member] = (target, name)
    return worker["Id"], bound


def worker_volume_sources(worker):
    identifier, volumes = worker
    return {member: (identifier, target) for member, (target, _) in volumes.items()}


@contextmanager
def staged_volume_files(output, files, sources, verify_quiesced):
    missing = {member for member, path in files.items() if not os.access(path, os.R_OK | os.X_OK)}
    if not missing:
        yield files
        return
    if not missing <= sources.keys():
        raise ValueError("An unreadable backup member has no verified container mount")
    verify_quiesced()
    output.mkdir(parents=True, mode=0o700, exist_ok=True)
    with TemporaryDirectory(prefix=".airflow-volumes-", dir=output) as temporary:
        staged = dict(files)
        for member in sorted(missing):
            identifier, target = sources[member]
            destination = Path(temporary) / member
            destination.mkdir(mode=0o700)
            docker("cp", f"{identifier}:{target}/.", str(destination), timeout=1800)
            staged[member] = destination
        yield staged


def broker_run(identifier):
    info = docker("exec", identifier, "valkey-cli", "--raw", "INFO", "server")
    run, = re.findall(r"^run_id:([a-f0-9]{40})$", info, flags=re.MULTILINE)
    return run


def ready(service):
    state = service["State"]
    return state["Status"] == "running" and state.get("Health", {}).get("Status") == "healthy"


def stop_service(role, settings, identifier):
    docker("stop", "--time", "60", identifier, timeout=75)
    state = inspect_service(role, settings, identifier)["State"]
    if state["Status"] != "exited" or state["ExitCode"] not in (0, 143) or state["OOMKilled"]:
        raise RuntimeError("A service did not stop gracefully")


def wait_ready(role, settings, identifier):
    deadline = time.monotonic() + 180
    while not ready(inspect_service(role, settings, identifier)):
        if time.monotonic() >= deadline:
            raise RuntimeError("A restarted service did not become healthy")
        time.sleep(2)


def write_journal(path, record):
    with NamedTemporaryFile(mode="w", dir=path.parent, prefix=".backup-journal-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(record, stream)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, path)
            fd = os.open(path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temporary.unlink(missing_ok=True)


def archive_details(archive):
    name, digest = archive.get("name", ""), archive.get("sha256", "")
    if not ARCHIVE_NAME.fullmatch(name) or not HEX_ID.fullmatch(digest):
        raise ValueError("The operation must have a verified capture and confirmed service recovery")
    return name, digest


def completed_archive(journal: Path, output: Path):
    if journal.is_symlink():
        raise ValueError("Use the backup operation journal")
    record = json.loads(journal.read_text())
    if record.get("released") is not True:
        raise ValueError("The operation must have a verified capture and confirmed service recovery")
    name, digest = archive_details(record.get("archive", {}))
    return output / name, digest


def unreplicated_archives(record):
    pending = list(record.get("pending_copies", []))
    if archive := record.get("archive"):
        name, digest = archive_details(archive)
        copy = record.get("independent_copy") or {}
        if (copy.get("status"), copy.get("archive"), copy.get("sha256")) != (
            "COPY_VERIFIED", name, digest,
        ) or not copy.get("filesystem_uuid"):
            pending.append(archive)
    names = [archive_details(item)[0] for item in pending]
    if len(set(names)) != len(names):
        raise ValueError("The backup journal duplicates a pending archive")
    return pending


@contextmanager
def backup_journal_lock(journal: Path):
    if not journal.is_absolute() or journal.is_symlink():
        raise ValueError("Use an absolute private journal path")
    lock_path = journal.with_suffix(journal.suffix + ".lock")
    with os.fdopen(os.open(lock_path, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if journal.is_symlink():
            raise ValueError("The operation journal must be a regular file")
        yield


def resume_services(journal, record, services, maintenance):
    for role in reversed(record["stop_attempted"]):
        if role not in record["stopped"]:
            identifier = record["containers"][role]
            state = inspect_service(role, services[role], identifier)["State"]
            if state["Running"]:
                stop_service(role, services[role], identifier)
            record["stopped"].append(role)
            write_journal(journal, record)
    for role in SERVICES:
        identifier = record["containers"][role]
        if role in record["stop_attempted"]:
            state = inspect_service(role, services[role], identifier)["State"]
            if not state["Running"]:
                docker("start", identifier, timeout=60)
            wait_ready(role, services[role], identifier)
    if record["stop_attempted"] and not all(
        ready(inspect_service(role, services[role], record["containers"][role])) for role in SERVICES
    ):
        raise RuntimeError("Keep Airflow paused until the application is healthy")
    maintenance("leave", record["operation_id"])
    record["released"] = True
    write_journal(journal, record)


def run_cycle(manifest, journal: Path, maintenance, *, output=None, key=None, recover=False):
    services = manifest["services"]
    if set(services) != set(SERVICES) or not journal.is_absolute() or journal.is_symlink():
        raise ValueError("Review the four backup services and use an absolute private journal path")
    fingerprint = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    journal.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    with backup_journal_lock(journal):
        previous = json.loads(journal.read_text()) if journal.exists() else None
        if recover:
            if previous and not previous["released"]:
                if previous["manifest_sha256"] != fingerprint:
                    raise ValueError("Resume must use the manifest recorded before disruption")
                resume_services(journal, previous, services, maintenance)
                return {"status": "SERVICES_AND_AIRFLOW_RESUMED", "archive": previous.get("archive")}
            return {"status": "NO_PENDING_BACKUP"}
        if previous and not previous["released"]:
            raise RuntimeError("Resume the previous backup operation before starting another")
        pending = unreplicated_archives(previous or {})

        files = {name: Path(path) for name, path in manifest["files"].items()}
        if (set(files) != MEMBERS or set(manifest["databases"]) != set(REQUIRED_RELATIONS)
                or any(not path.is_absolute() or path.is_symlink() for path in files.values())):
            raise ValueError("Use the reviewed absolute directories for all backup members")
        dsns = {slot: os.environ[name] for slot, name in manifest["databases"].items()}
        check_configuration(files["configuration"], manifest["release"])
        key_bytes(key)

        def verify_state():
            return verify_airflow_state(manifest["maintenance"], manifest["release"], files)

        worker_state = verify_state()
        containers = {}
        for role in SERVICES:
            service = inspect_service(role, services[role])
            if not ready(service):
                raise RuntimeError("A reviewed application service is not healthy before maintenance")
            validate_mounts(role, service, files)
            containers[role] = service["Id"]
        operation = uuid4().hex
        record = {"operation_id": operation, "manifest_sha256": fingerprint, "containers": containers,
                  "release": manifest["release"], "environment": manifest["maintenance"]["environment"],
                  "stop_attempted": [], "stopped": [], "released": False}
        if pending:
            record["pending_copies"] = pending
        write_journal(journal, record)

        def held():
            if any(inspect_service(role, services[role], containers[role])["State"]["Status"] != "exited"
                   for role in SERVICES):
                raise RuntimeError("An application service restarted in the backup window")
            window = maintenance("check", operation)
            if verify_state() != worker_state:
                raise RuntimeError("The Airflow worker or state volumes changed in the backup window")
            return window

        def stop(role):
            record["stop_attempted"].append(role)
            write_journal(journal, record)
            stop_service(role, services[role], containers[role])
            record["stopped"].append(role)
            write_journal(journal, record)

        try:
            maintenance("enter", operation)
            stop("api")
            stop("mcp")
            drain = json.loads(docker("exec", containers["paperless"], "python", "-c", PAPERLESS_DRAIN, timeout=30))
            counts = drain["counts"]
            if (set(counts) != {"active", "reserved", "scheduled"} or any(value != 0 for value in counts.values())
                    or drain["broker_run"] != broker_run(containers["broker"])):
                raise RuntimeError("Paperless work is active or its worker uses a different broker")
            stop("paperless")
            if int(docker("exec", containers["broker"], "valkey-cli", "--raw", "EVAL", BROKER_QUEUE_COUNT, "0")):
                raise RuntimeError("Paperless queued work changed during drainage")
            stop("broker")
            sources = worker_volume_sources(worker_state) | {
                member: (containers[role], target) for role, mounts in MOUNTS.items() for member, target in mounts.items()
            }
            with staged_volume_files(output, files, sources, held) as staged:
                archive = capture(output, key, dsns, staged, release=manifest["release"], quiesced=True,
                                  verify_maintenance=held)
            record["archive"] = {"name": archive.name, "sha256": file_digest(archive)}
            write_journal(journal, record)
        finally:
            resume_services(journal, record, services, maintenance)
        return {"status": "CAPTURE_VERIFIED_AND_SERVICES_RESUMED", **record["archive"]}
