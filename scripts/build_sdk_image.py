"""Offline, hash-reviewed SDK-only upgrade of an existing application image.

The complete runtime lock and installed dependency inventory must stay identical
except for the official PIF wheel. No dependency resolver or network is used.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import zipfile
from datetime import datetime, timezone

from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT

OLD_WHEEL = "pif_sdk-0.3.3-py3-none-any.whl"
NEW_WHEEL = "pif_sdk-0.3.4-py3-none-any.whl"
OLD_SHA = "c749aaa6a3645c597617b4dd8fba121c533be4eb82b5a7263c3b004ad266a488"
NEW_SHA = "56ce4af7894726dc3c7279b6488a857b84946944a2452e15826bdba8c6ee5f1f"


def normalized_lock(value):
    return "\n".join(line for line in value.splitlines() if not line.lstrip().startswith("#"))


def wheel_dependencies(path):
    with zipfile.ZipFile(path) as archive:
        names = [name for name in archive.namelist() if name.endswith(".dist-info/METADATA")]
        assert len(names) == 1
        return [line for line in archive.read(names[0]).decode().splitlines()
                if line.startswith(("Requires-Dist:", "Requires-Python:"))]


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", args.base)
    assert re.fullmatch(r"pdkp-knowledge:[a-z0-9][a-z0-9_.-]+", args.tag)
    directory = ROOT / "local/production" / (
        "sdk-build-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)

    def docker(*arguments):
        result = subprocess.run(["docker", *arguments], capture_output=True, timeout=600)
        if result.returncode:
            save(directory / "docker-error.private.json", {
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace")})
            raise RuntimeError("Offline SDK build failed; diagnostics remain private")
        return result.stdout

    def probe(image, code):
        return docker("run", "--rm", "--network", "none", "--read-only", "--entrypoint",
                      "python", image, "-c", code).decode()

    for name, digest in [(OLD_WHEEL, OLD_SHA), (NEW_WHEEL, NEW_SHA)]:
        assert hashlib.sha256((ROOT / "vendor/pif-sdk" / name).read_bytes()).hexdigest() == digest
    assert wheel_dependencies(ROOT / "vendor/pif-sdk" / OLD_WHEEL) == wheel_dependencies(
        ROOT / "vendor/pif-sdk" / NEW_WHEEL)
    previous = probe(args.base, "from pathlib import Path; print(Path('/app/deploy/requirements.runtime.txt').read_text(),end='')")
    current = (ROOT / "deploy/requirements.runtime.txt").read_text()
    assert previous.count(OLD_WHEEL) == 1 and current.count(NEW_WHEEL) == 1
    assert normalized_lock(previous) == normalized_lock(current.replace(NEW_WHEEL, OLD_WHEEL).replace(NEW_SHA, OLD_SHA))
    inventory = "import importlib.metadata as m,json; print(json.dumps({d.metadata['Name'].lower():d.version for d in m.distributions()}))"
    before = json.loads(probe(args.base, inventory))
    assert before["pif-sdk"] == "0.3.3"
    base_tag = "pdkp-knowledge:sdk-base-" + args.base.removeprefix("sha256:")
    docker("image", "tag", args.base, base_tag)
    assert json.loads(docker("image", "inspect", base_tag))[0]["Id"] == args.base
    docker("build", "--pull=false", "--network=none", "--file", "deploy/Containerfile.knowledge-sdk",
           "--build-arg", "KNOWLEDGE_BASE=" + base_tag, "--tag", args.tag, str(ROOT))
    image = json.loads(docker("image", "inspect", args.tag))[0]["Id"]
    after = json.loads(probe(image, inventory))
    expected = dict(before, **{"pif-sdk": "0.3.4"})
    assert after == expected, "Only the reviewed SDK may change"
    probe(image, "from pif_sdk import PIFClient; assert callable(PIFClient.audit)")
    result = {"status": "PASS", "image": image, "base": args.base, "sdk_sha256": NEW_SHA,
              "runtime_lock_sha256": hashlib.sha256(current.encode()).hexdigest(),
              "transitive_dependencies_unchanged": True, "official_audit_available": True,
              "build_network": "none", "services_updated": False}
    save(directory / "result.private.json", result)
    save(ROOT / "local/production/sdk-build.latest.private.json", {"directory": str(directory)})
    print(json.dumps(result))


if __name__ == "__main__":
    main()
