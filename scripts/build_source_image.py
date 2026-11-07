"""Build a code-only image offline from an explicitly reviewed local image.

The unchanged dependency lock and SDK are checked inside the build. This does
not install dependencies, pull images, deploy services or apply migrations.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tomllib
from datetime import datetime, timezone

from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", args.base):
        raise ValueError("An immutable reviewed base image ID is required")
    if not re.fullmatch(r"pdkp-knowledge:[a-z0-9][a-z0-9_.-]+", args.tag):
        raise ValueError("Use a project-local image tag")
    os.umask(0o077)
    directory = ROOT / "local/production" / (
        "source-build-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True)
        if result.returncode:
            save(directory / "docker-error.private.json", {
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace"),
            })
            raise RuntimeError("Offline build failed; diagnostics stay private")
        return result.stdout

    base = json.loads(docker("image", "inspect", args.base))[0]
    assert base["Id"] == args.base and base["Config"]["User"] == "1000:1000"
    # Docker FROM requires a local tag; verify that tag still resolves to the
    # reviewed ID immediately before the build, and never allow a registry pull.
    base_tag = "pdkp-knowledge:base-" + args.base.removeprefix("sha256:")
    docker("image", "tag", args.base, base_tag)
    assert json.loads(docker("image", "inspect", base_tag))[0]["Id"] == args.base
    sdk_wheel = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["uv"]["sources"]["pif-sdk"]["path"]
    hashes = {"RUNTIME_LOCK_SHA256": hashlib.sha256(
        (ROOT / "deploy/requirements.runtime.txt").read_bytes()).hexdigest(),
        "SDK_SHA256": hashlib.sha256(
            (ROOT / sdk_wheel).read_bytes()).hexdigest()}
    arguments = ["build", "--pull=false", "--network=none", "--file",
                 "deploy/Containerfile.knowledge-sources", "--tag", args.tag,
                 "--build-arg", "KNOWLEDGE_BASE=" + base_tag,
                 "--build-arg", "SDK_WHEEL=" + sdk_wheel]
    for key, value in hashes.items():
        arguments += ["--build-arg", key + "=" + value]
    docker(*arguments, str(ROOT))
    image = json.loads(docker("image", "inspect", args.tag))[0]["Id"]
    result = {"status": "PASS", "image": image, "base": args.base,
              "tag": args.tag, "dependency_hashes": hashes,
              "build_network": "none", "registry_pull": False,
              "services_updated": False}
    save(directory / "result.private.json", result)
    save(ROOT / "local/production/source-build.latest.private.json", {"directory": str(directory)})
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
