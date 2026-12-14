"""Verify the candidate inference image and the application's installed dependency lock."""

import argparse
import json
import re
import subprocess
from pathlib import Path

APPLICATION_LABEL = "io.pdkp.inference.application-image-id"
REVISION_LABEL = "org.opencontainers.image.revision"
DEPENDENCIES = """
import hashlib
import json
from importlib.metadata import distributions

packages = sorted((dist.metadata['Name'].lower().replace('_', '-'), dist.version,
                   hashlib.sha256(dist.read_text('RECORD').encode()).hexdigest()) for dist in distributions())
assert packages and all(name != 'pif-sdk' for name, _, _ in packages)
print(hashlib.sha256(json.dumps(packages).encode()).hexdigest())
"""
INFERENCE_MODULES = """
import os
from importlib.util import find_spec
from pathlib import Path

from knowledge import inference_relay, inference_runtime
from pdkp_ai.model_policy import MODELS

assert os.listdir('/sys/class/net') == ['lo'] and not Path('/dev/nvidiactl').exists()
assert set(path.name for path in Path('/app/src').iterdir()) == {'knowledge', 'pdkp_ai'}
assert set(path.name for path in Path('/app/src/knowledge').iterdir()) == {
    '__init__.py', 'inference_relay.py', 'inference_runtime.py',
}
assert set(path.name for path in Path('/app/src/pdkp_ai').iterdir()) == {'__init__.py', 'model_policy.py'}
assert len(MODELS) == 2 and find_spec('pif_sdk') is None
assert callable(inference_relay.main) and callable(inference_runtime.main)
"""


def docker(*args):
    return subprocess.run(["docker", *args], check=True, capture_output=True, timeout=120, text=True).stdout


def inspect(image):
    metadata, = json.loads(docker("image", "inspect", image))
    return metadata


def in_image(image, program):
    return docker("run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--cap-drop", "ALL",
                  "--security-opt", "no-new-privileges", "--entrypoint", "python", image, "-B", "-c", program).strip()


def smoke(inference, application, revision):
    if not __debug__ or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("An exact source revision and enabled Python assertions are required")
    app, gpu = inspect(application), inspect(inference)
    assert app["Id"] != gpu["Id"] and app["Config"]["Labels"][REVISION_LABEL] == revision
    labels = gpu["Config"]["Labels"]
    assert labels[REVISION_LABEL] == revision and labels[APPLICATION_LABEL] == app["Id"]
    config = gpu["Config"]
    assert config["User"] == "1000:1000" and not config.get("Volumes") and not config.get("ExposedPorts")
    assert config["Entrypoint"] == ["python", "-m", "knowledge.inference_runtime"]
    assert in_image(app["Id"], DEPENDENCIES) == in_image(gpu["Id"], INFERENCE_MODULES + DEPENDENCIES)
    return {"status": "PASS", "image_id": gpu["Id"], "application_image_id": app["Id"], "revision": revision,
            "dependency_lock_matches": True, "offline_image": True, "no_pif_runtime": True,
            "private_data_used": False, "inference_executed": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--application", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = smoke(args.image, args.application, args.commit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
