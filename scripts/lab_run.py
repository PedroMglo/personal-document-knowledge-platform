import json
import os
import sys

from scripts.lab_env import ROOT, configure

configure()
secrets = ROOT / "local/paperless.lab.json"
if secrets.exists():
    os.environ.update(json.loads(secrets.read_text()))
if len(sys.argv) < 2:
    raise SystemExit("Usage: python -m scripts.lab_run knowledge [args]")
if sys.argv[1] == "knowledge":
    from knowledge.cli import main

    sys.argv = sys.argv[1:]
    main()
else:
    import subprocess

    raise SystemExit(subprocess.run(sys.argv[1:], env=os.environ, check=False).returncode)
