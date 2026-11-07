"""Reproducible startup restricted to the project's disposable Compose lab."""

import os
import subprocess
import sys

from scripts.lab_env import ROOT
from scripts.qa_guard import require_legacy_archive_available


def main():
    require_legacy_archive_available(ROOT)
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src") + os.pathsep + str(ROOT), PDKP_DISPOSABLE="yes")
    compose = ["docker", "compose", "--progress", "plain", "-f", str(ROOT / "deploy/compose.lab.yaml")]
    private_env = ROOT / "local/lab.private.env"
    if private_env.exists():
        compose += ["--env-file", str(private_env)]
    subprocess.run(compose + ["up", "-d", "--wait", "postgres", "broker"], env=env, check=True)
    for module in ["lab_databases", "lab_migrate"]:
        subprocess.run([sys.executable, "-m", "scripts." + module], env=env, check=True)
    if not (ROOT / "local/identities.lab.json").exists():
        subprocess.run([sys.executable, "-m", "scripts.lab_identity"], env=env, check=True)
    subprocess.run(
        compose + ["up", "-d", "--wait", "--wait-timeout", "300", "paperless"], env=env, check=True
    )


if __name__ == "__main__":
    main()
