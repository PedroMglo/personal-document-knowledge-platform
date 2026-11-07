"""Local promotion of the exact signed, dev-tested release image.

Only existing Knowledge API/MCP/reconciler containers are eligible. No database
migrations, PIF lifecycle, Paperless, models, network or global services change.
"""

import argparse
import asyncio
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from knowledge.operator import DEFAULT_CONFIG, Profiles, private_json, token_for
from scripts.ci_candidate import REPOSITORY, TAG, digest, verify
from scripts.daily_production_backup import durable_json, private_file
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY
from scripts.production_status import backup_status

BASE = DIRECTORY / "deployments"
ENVIRONMENT = DIRECTORY / "paperless.compose.private.env"
NAMES = ["pdkp-production-" + kind + "-1" for kind in ["api", "mcp", "reconciler"]]


def command(args, directory, name, *, input_data=None, timeout=180):
    result = subprocess.run(args, input=input_data, capture_output=True, timeout=timeout)
    durable_json(
        directory / (name + ".private.json"),
        {
            "returncode": result.returncode,
            "stdout": result.stdout.decode(errors="replace"),
            "stderr": result.stderr.decode(errors="replace"),
        },
    )
    if result.returncode:
        raise RuntimeError("Release operation failed; inspect private diagnostics")
    return result.stdout


def docker(directory, name, *args, **kwargs):
    return command(["docker", *args], directory, name, **kwargs)


def compose(directory, name, *services):
    args = [
        "docker",
        "compose",
        "--env-file",
        str(ROOT / "config/office-images.example.env"),
        "--env-file",
        str(ENVIRONMENT),
        "-p",
        "pdkp-production",
    ]
    for file in ["compose.yaml", "compose.office.yaml", "compose.knowledge.yaml"]:
        args += ["-f", str(ROOT / "deploy" / file)]
    args += ["--profile", "indexing", "up", "-d", "--no-deps", "--force-recreate", *services]
    command(args, directory, name, timeout=300)


def inspect_images(directory):
    rows = json.loads(docker(directory, "inspect-current", "inspect", *NAMES))
    for row, name in zip(rows, NAMES, strict=True):
        assert (
            row["Name"] == "/" + name
            and row["Config"]["Labels"]["com.docker.compose.project"] == "pdkp-production"
        )
        assert row["State"]["Running"] and row["Config"]["User"] == "1000:1000"
    images = {row["Image"] for row in rows}
    assert len(images) == 1, "Recover a partially changed application before promoting"
    return images.pop()


def database_files(image, directory, name):
    probe = "import json,hashlib,pathlib; print(json.dumps({str(p.relative_to('/app')):hashlib.sha256(p.read_bytes()).hexdigest() for p in pathlib.Path('/app/db').rglob('*.sql')}))"
    return json.loads(
        docker(
            directory,
            name,
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges:true",
            "--entrypoint",
            "python",
            image,
            "-c",
            probe,
        )
    )


def replace_image(body, image):
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", image)
    lines = body.decode().splitlines()
    assert sum(line.startswith("KNOWLEDGE_IMAGE=") for line in lines) == 1
    return (
        "\n".join(
            "KNOWLEDGE_IMAGE=" + image if line.startswith("KNOWLEDGE_IMAGE=") else line for line in lines
        )
        + "\n"
    ).encode()


def write_environment(body):
    with tempfile.NamedTemporaryFile(dir=ENVIRONMENT.parent, prefix=".promotion-", delete=False) as stream:
        temporary = Path(stream.name)
        os.chmod(temporary, 0o600)
        stream.write(body)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        os.replace(temporary, ENVIRONMENT)
        descriptor = os.open(ENVIRONMENT.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)


def deployment_sources():
    paths = [
        ROOT / "deploy" / name for name in ["compose.yaml", "compose.office.yaml", "compose.knowledge.yaml"]
    ]
    paths += [
        DIRECTORY / name
        for name in [
            "domains.yaml",
            "identities.json",
            "api.runtime.json",
            "mcp.runtime.json",
            "sync.runtime.json",
            "pif-bindings.json",
        ]
    ]
    return {str(path): digest(path) for path in paths}


def ready():
    profile = Profiles.model_validate(private_json(DEFAULT_CONFIG)).profiles["main"]
    token = token_for(profile)
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as client:
        for _ in range(60):
            try:
                response = client.get(profile.api_base + "/healthz")
                if response.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(1)
        else:
            raise RuntimeError("Promoted API readiness failed")
        assert client.get(profile.api_base + "/v1/domains").status_code == 401
        response = client.get(profile.api_base + "/v1/domains", headers={"Authorization": "Bearer " + token})
        response.raise_for_status()
        domains = response.json()

    async def mcp():
        async with httpx.AsyncClient(
            headers={"Authorization": "Bearer " + token}, trust_env=False, timeout=30
        ) as client:
            async with streamable_http_client(profile.mcp_url, http_client=client) as streams:
                async with ClientSession(streams[0], streams[1]) as session:
                    await session.initialize()
                    assert len((await session.list_tools()).tools) == 9
                    reply = await session.call_tool("list_knowledge_domains", {})
                    assert not reply.isError

    asyncio.run(mcp())
    return {"domains": domains, "mcp_tools": 9, "anonymous_denied": True, "inference_executed": False}


def stable_gate(directory):
    gate = json.loads((directory / "release-gates.json").read_text())
    assert gate["stable_release_approved"] is True, "Local E2E acceptance blocks production promotion"


def plan(release_directory, tag):
    candidate = verify(release_directory)
    assert TAG.fullmatch(tag) and "-rc." not in tag and TAG.fullmatch(tag)[1] == candidate["version"]
    stable_gate(release_directory)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    directory = BASE / stamp
    directory.mkdir(mode=0o700, parents=True)
    command(
        [
            sys.executable,
            "-m",
            "scripts.verify_release_origin",
            "--run",
            str(candidate["ci_run_id"]),
            "--tag",
            tag,
            "--candidate",
            str(release_directory),
            "--output",
            str(directory / "origin.private.json"),
        ],
        directory,
        "verify-origin",
    )
    backup = backup_status()
    assert backup["daily"] == "PASS" and backup["offsite_verified"] and backup["hours_since_update"] <= 24
    assert not backup["restart_required"]
    previous = inspect_images(directory)
    # Loading only caches a signed/dev-tested image. No service changes in plan.
    with (release_directory / "knowledge-image.tar.gz").open("rb") as stream:
        result = subprocess.run(["docker", "load"], stdin=stream, capture_output=True, timeout=600)
    assert result.returncode == 0, "Signed image archive could not be loaded"
    metadata = json.loads(docker(directory, "inspect-candidate", "image", "inspect", candidate["image_id"]))[
        0
    ]
    assert metadata["Id"] == candidate["image_id"] and metadata["Config"]["User"] == "1000:1000"
    assert not metadata["Config"].get("Volumes")
    assert database_files(previous, directory, "old-migrations") == database_files(
        candidate["image_id"], directory, "new-migrations"
    ), "Migration changes need a separate reviewed migration plan"
    private_file(ENVIRONMENT)
    value = {
        "api_version": "pdkp/promotion/v1",
        "tag": tag,
        "repository": REPOSITORY,
        "commit": candidate["commit"],
        "candidate_directory": str(release_directory),
        "candidate_sha256": digest(release_directory / "candidate.json"),
        "previous_image": previous,
        "image_id": candidate["image_id"],
        "environment_sha256": digest(ENVIRONMENT),
        "deployment_sources": deployment_sources(),
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "backup_status": backup,
        "before_clients": ready(),
        "database_migrations": False,
        "services": ["api", "mcp", "reconciler"],
    }
    target = directory / "plan.private.json"
    durable_json(target, value)
    print(
        json.dumps(
            {
                "status": "PLAN",
                "plan": str(target),
                "approve_sha256": digest(target),
                "image_id": candidate["image_id"],
                "services": value["services"],
                "database_migrations": False,
            }
        )
    )


def apply(path, approved_hash):
    private_file(path)
    assert digest(path) == approved_hash, "Approve the exact reviewed plan bytes"
    value = json.loads(path.read_text())
    assert value["api_version"] == "pdkp/promotion/v1" and value["repository"] == REPOSITORY
    directory = path.parent
    assert directory.parent == BASE and not directory.is_symlink()
    candidate_directory = Path(value["candidate_directory"])
    assert digest(candidate_directory / "candidate.json") == value["candidate_sha256"]
    candidate = verify(candidate_directory)
    stable_gate(candidate_directory)
    assert candidate["image_id"] == value["image_id"]
    assert (datetime.now(timezone.utc) - datetime.fromisoformat(value["created_utc"])).total_seconds() < 86400
    lock = (DIRECTORY / "maintenance-coordinator.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert json.loads((DIRECTORY / "maintenance-operation.private.json").read_text())["recovery_complete"]
    assert (
        digest(ENVIRONMENT) == value["environment_sha256"]
        and inspect_images(directory) == value["previous_image"]
    )
    backup = backup_status()
    assert backup["daily"] == "PASS" and backup["offsite_verified"] and backup["hours_since_update"] <= 24
    original = ENVIRONMENT.read_bytes()
    assert deployment_sources() == value["deployment_sources"], (
        "Deployment configuration changed after review"
    )
    changed = replace_image(original, value["image_id"])
    (directory / "environment-before.private.env").write_bytes(original)
    journal = {**value, "status": "INTENT", "recovery_complete": False, "environment_after_sha256": None}
    target = directory / "result.private.json"
    durable_json(target, journal)
    try:
        docker(directory, "pause-reconciler", "stop", "--time", "60", NAMES[2])
        write_environment(changed)
        journal["environment_after_sha256"] = digest(ENVIRONMENT)
        durable_json(target, journal)
        compose(directory, "promote-api-mcp", "api", "mcp")
        assert ready()["domains"] == value["before_clients"]["domains"]
        compose(directory, "resume-reconciler", "reconciler")
        assert inspect_images(directory) == value["image_id"]
        journal.update(status="PASS", recovery_complete=True)
    except BaseException:
        # Do not overwrite another operator's concurrent private configuration.
        assert ENVIRONMENT.read_bytes() in [original, changed], (
            "Configuration changed; owner recovery required"
        )
        write_environment(original)
        compose(directory, "rollback", "api", "mcp", "reconciler")
        assert inspect_images(directory) == value["previous_image"]
        ready()
        journal.update(status="FAILED_ROLLED_BACK", recovery_complete=True)
        durable_json(target, journal)
        raise
    durable_json(target, journal)
    durable_json(BASE / "latest.private.json", {"directory": str(directory)})
    print(
        json.dumps(
            {
                "status": "PASS",
                "image_id": value["image_id"],
                "previous_image": value["previous_image"],
                "database_migrations": False,
                "inference_executed": False,
                "rollback_journal": str(target),
            }
        )
    )


def fetch(tag):
    assert TAG.fullmatch(tag)
    directory = ROOT / "local/releases" / tag
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    missing = [
        name
        for name in ["candidate.json", "dev-smoke.json", "release-gates.json", "knowledge-image.tar.gz"]
        if not (directory / name).exists()
    ]
    if missing:
        command(
            [
                "gh",
                "release",
                "download",
                tag,
                "--repo",
                REPOSITORY,
                "--dir",
                str(directory),
                *(argument for name in missing for argument in ["--pattern", name]),
            ],
            directory,
            "download",
            timeout=1800,
        )
    value = verify(directory)
    print(
        json.dumps({"status": "FETCHED_VERIFIED", "directory": str(directory), "image_id": value["image_id"]})
    )


def rollback(path, approved_hash):
    private_file(path)
    assert digest(path) == approved_hash
    value = json.loads(path.read_text())
    assert value["api_version"] == "pdkp/promotion/v1" and path.parent.parent == BASE
    directory = path.parent
    lock = (DIRECTORY / "maintenance-coordinator.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert deployment_sources() == value["deployment_sources"]
    original_path = directory / "environment-before.private.env"
    private_file(original_path)
    original = original_path.read_bytes()
    assert ENVIRONMENT.read_bytes() in [original, replace_image(original, value["image_id"])], (
        "Private configuration changed; review recovery first"
    )
    rows = json.loads(docker(directory, "rollback-current", "inspect", *NAMES))
    assert all(row["Image"] in [value["previous_image"], value["image_id"]] for row in rows), (
        "Preserve an unrelated replacement"
    )
    write_environment(original)
    compose(directory, "explicit-rollback", "api", "mcp", "reconciler")
    assert inspect_images(directory) == value["previous_image"]
    ready()
    target = directory / "result.private.json"
    result = json.loads(target.read_text())
    result.update(status="ROLLED_BACK", recovery_complete=True)
    durable_json(target, result)
    print(
        json.dumps({"status": "ROLLED_BACK", "image_id": value["previous_image"], "database_changes": False})
    )


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["fetch", "plan", "apply", "rollback"])
    parser.add_argument("--tag")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--plan", type=Path)
    parser.add_argument("--approve-sha256")
    args = parser.parse_args()
    if args.action == "fetch":
        fetch(args.tag)
    elif args.action == "plan":
        plan(args.directory.resolve(), args.tag)
    elif args.action == "apply":
        apply(args.plan.resolve(), args.approve_sha256)
    else:
        rollback(args.plan.resolve(), args.approve_sha256)


if __name__ == "__main__":
    main()
