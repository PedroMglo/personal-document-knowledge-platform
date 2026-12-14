"""Switch the Knowledge API and MCP to a reviewed Airflow release image."""

import argparse
import fcntl
import json
import os
import re
import sys
from contextlib import ExitStack
from pathlib import Path

from knowledge.airflow_backup_cycle import docker, ready, write_journal
from knowledge.airflow_recovery import RELEASE
from knowledge.backup import file_digest
from knowledge.db import ROOT
from scripts.airflow_recovery import check_airflow_maintenance
from scripts.ci_candidate import verify

PROJECT = "pdkp-production"
SERVICES = ("api", "mcp")
PAPERLESS_SERVICES = {"paperless", "broker", "tika", "gotenberg"}
AIRFLOW_COMPOSE = "compose.knowledge-airflow.yaml"
ENTRYPOINT = ["python", "-m", "knowledge.serving"]
IMAGE = re.compile(r"sha256:[a-f0-9]{64}")


def container_states():
    running_services = docker("ps", "--format", '{{.Label "com.docker.compose.service"}}',
                              "--filter", f"label=com.docker.compose.project={PROJECT}").splitlines()
    if set(running_services).difference(SERVICES, PAPERLESS_SERVICES):
        raise RuntimeError("The reviewed Knowledge application project has another running service")
    result = {}
    for role in SERVICES:
        ids = docker("ps", "--all", "--quiet", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}",
                     "--filter", f"label=com.docker.compose.service={role}").splitlines()
        if not ids:
            continue
        if len(ids) != 1:
            raise RuntimeError("Resolve duplicate Knowledge service containers before the cutover")
        state, = json.loads(docker("inspect", "--type", "container", ids[0]))
        labels = state["Config"]["Labels"]
        if (state["Id"] != ids[0] or labels["com.docker.compose.project"] != PROJECT
                or labels["com.docker.compose.service"] != role):
            raise RuntimeError("The inspected Knowledge container changed during observation")
        result[role] = {"id": state["Id"], "image": state["Image"], "running": state["State"]["Running"],
                        "ready": ready(state)}
    return result


def inspect_image(image):
    if not IMAGE.fullmatch(image):
        raise ValueError("An immutable local image ID is required")
    state, = json.loads(docker("image", "inspect", image))
    config = state["Config"]
    if state["Id"] != image or config["User"] != "1000:1000" or config.get("Volumes"):
        raise ValueError("The local image differs from the reviewed Knowledge runtime")
    return config


def inputs(path, baseline=None):
    prod = ROOT / "local/production"
    files = [ROOT / "deploy" / AIRFLOW_COMPOSE]
    files.extend(prod / name for name in ("api.runtime.json", "mcp.runtime.json", "domains.yaml", "identities.json"))
    if any(item.is_symlink() or not item.is_file() for item in files) or path.is_symlink():
        raise ValueError("The reviewed Compose and runtime inputs must be regular files")
    result = {str(item): file_digest(item) for item in files}
    if baseline is not None and result != baseline:
        raise RuntimeError("The reviewed application inputs changed since the operation started")
    return result


def compose(directory, image, *arguments):
    # Compose receives the image only. The previous and candidate images have separate files.
    if not IMAGE.fullmatch(image):
        raise ValueError("An immutable local image ID is required")
    image_env = directory / (image.removeprefix("sha256:") + ".env")
    body = f"KNOWLEDGE_IMAGE={image}\n"
    try:
        with os.fdopen(os.open(image_env, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w") as stream:
            stream.write(body)
    except FileExistsError:
        if image_env.is_symlink() or image_env.read_text() != body:
            raise RuntimeError("The operation's Compose image binding changed") from None
    return docker("compose", "--env-file", str(image_env), "-p", PROJECT, "-f", str(ROOT / "deploy" / AIRFLOW_COMPOSE),
                  *arguments, timeout=220)


def rollback(record, path):
    previous = record["previous"]
    if previous and previous.get("compose") != AIRFLOW_COMPOSE:
        raise ValueError("Rollback requires a previously reviewed Airflow application image")
    inputs(path, record["inputs"])
    current = container_states()
    before = record["before"]
    resumed = record["status"] == "ROLLING_BACK"
    if any(state["image"] != record["image"] and state["id"] != before.get(role, {}).get("id")
           and not (resumed and state["image"] == before.get(role, {}).get("image"))
           for role, state in current.items()):
        raise RuntimeError("An unrelated replacement appeared during the Knowledge cutover")
    record["status"] = "ROLLING_BACK"
    write_journal(path, record)
    stop = [state["id"] for role, state in current.items() if role not in before and state["running"]]
    if stop:
        docker("stop", "--time", "30", *stop, timeout=40)
    if before and any(any(current.get(role, {}).get(key) != old[key] for key in ("image", "running", "ready"))
                      for role, old in before.items()):
        compose(path.parent, previous["image"], "up", "--no-start", "--no-deps", "--no-build",
                "--pull", "never", *before)
        states = container_states()
        stopped = [states[role]["id"] for role, old in before.items() if not old["running"] and states[role]["running"]]
        if stopped:
            docker("stop", "--time", "30", *stopped, timeout=40)
        running = [role for role, old in before.items() if old["running"]]
        if running:
            compose(path.parent, previous["image"], "start", "--wait", "--wait-timeout", "150",
                    *running)
    observed = container_states()
    if any(role not in observed or observed[role]["image"] != old["image"] or
           observed[role]["running"] != old["running"] or (old["ready"] and not observed[role]["ready"])
           for role, old in before.items()) or any(state["running"] for role, state in observed.items() if role not in before):
        raise RuntimeError("The former Knowledge application state could not be verified")
    record["status"] = "ROLLED_BACK"
    write_journal(path, record)


def promote(manifest, path, *, recover=False):
    release, image = manifest["release"], manifest["image"]
    maintenance = manifest["maintenance"]
    backup_path = Path(manifest["backup_journal"])
    if (not RELEASE.fullmatch(release) or not IMAGE.fullmatch(image) or maintenance["environment"] != "prd"
            or not path.is_absolute() or path.is_symlink() or not backup_path.is_absolute() or backup_path.is_symlink()
            or path == backup_path or path.parent.stat().st_mode & 0o077):
        raise ValueError("Use the reviewed production release and private absolute operation paths")

    with ExitStack() as stack:
        locks = {ROOT / "local/production/maintenance-coordinator.lock", backup_path.with_suffix(backup_path.suffix + ".lock"),
                 path.with_suffix(path.suffix + ".lock")}
        for lock in sorted(locks):
            stream = stack.enter_context(os.fdopen(os.open(lock, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600), "w"))
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if backup_path.exists() and json.loads(backup_path.read_text())["released"] is not True:
            raise RuntimeError("Finish the interrupted application backup before the cutover")
        window = check_airflow_maintenance(maintenance, release)
        binding = {"release": release, "image": image, "window_id": window["window_id"]}
        if path.exists():
            record = json.loads(path.read_text())
            if (record["release"], record["image"]) != (release, image):
                raise ValueError("Use the recorded release and image to recover this operation")
            if not recover:
                inputs(path, record["inputs"])
                observed = container_states()
                if (record["status"] == "SERVICES_HEALTHY" and set(observed) == set(SERVICES)
                        and all(state["image"] == image and state["ready"] for state in observed.values())):
                    docker("exec", observed["api"]["id"], "python", "-m", "knowledge.serving", "check-index", timeout=60)
                    return record["status"]
                raise RuntimeError("Resolve the recorded operation before applying another application change")
            record["recovery_window_id"] = window["window_id"]
            rollback(record, path)
            return record["status"]
        if recover:
            raise ValueError("The application cutover journal is missing")

        candidate_directory = Path(manifest["candidate_directory"])
        if not candidate_directory.is_absolute() or candidate_directory.is_symlink():
            raise ValueError("Use the absolute directory of the reviewed CI artifact")
        candidate_manifest = candidate_directory / "candidate.json"
        if candidate_manifest.is_symlink():
            raise ValueError("Use a regular CI candidate manifest")
        candidate_sha256 = file_digest(candidate_manifest)
        candidate = verify(candidate_directory, require_airflow=True)
        if file_digest(candidate_manifest) != candidate_sha256:
            raise RuntimeError("The CI candidate manifest changed during verification")
        if (candidate["commit"], candidate["image_id"]) != (release, image):
            raise ValueError("The reviewed CI artifact differs from the requested application release")
        config = inspect_image(image)
        if config["Entrypoint"] != ENTRYPOINT or (config.get("Labels") or {}).get("org.opencontainers.image.revision") != release:
            raise ValueError("The candidate is not the reviewed HTTP image for this Airflow revision")
        before = container_states()
        previous = None
        if before:
            (previous_id,) = {entry["image"] for entry in before.values()}
            if inspect_image(previous_id)["Entrypoint"] != ENTRYPOINT:
                raise ValueError("The installed image must be an Airflow release before promotion")
            previous = {"compose": AIRFLOW_COMPOSE, "image": previous_id}
        record = {**binding, "candidate_sha256": candidate_sha256,
                  "inputs": inputs(path), "before": before, "previous": previous, "status": "INTENT"}
        write_journal(path, record)
        try:
            compose(path.parent, image, "up", "--detach", "--no-build", "--no-deps", "--pull",
                    "never", "--wait", "--wait-timeout", "150", *SERVICES)
            observed = container_states()
            if set(observed) != set(SERVICES) or any(row["image"] != image or not row["ready"] for row in observed.values()):
                raise RuntimeError("The verified API and MCP image did not become healthy")
            docker("exec", observed["api"]["id"], "python", "-m", "knowledge.serving", "check-index", timeout=60)
            inputs(path, record["inputs"])
            if check_airflow_maintenance(maintenance, release) != window:
                raise RuntimeError("The reviewed Airflow maintenance window changed during the cutover")
        except Exception:
            if check_airflow_maintenance(maintenance, release) == window:
                rollback(record, path)
            raise

        record.update(status="SERVICES_HEALTHY", after=observed)
        write_journal(path, record)
        return record["status"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("apply", "rollback"))
    parser.add_argument("manifest", type=Path)
    parser.add_argument("journal", type=Path)
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text())
        status = promote(manifest, args.journal, recover=args.action == "rollback")
    except Exception as error:
        print(f"Knowledge application cutover failed ({type(error).__name__})", file=sys.stderr)
        return 1
    print(json.dumps({"status": status, "release": manifest["release"], "image": manifest["image"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
