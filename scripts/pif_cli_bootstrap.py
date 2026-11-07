"""Initialize the disposable consumer-owned PIF state through the official CLI."""

import json
import os
import subprocess
import sys
from pathlib import Path


def call(*args):
    result = subprocess.run([sys.executable, "-m", "pif.cli", *args], capture_output=True, timeout=120)
    if result.returncode:
        raise RuntimeError("PIF operator command failed: " + args[0])
    return json.loads(result.stdout)


def main():
    os.umask(0o077)
    expected = Path("/workspace/local/e2e_real/pif")
    if Path(os.environ["PIF_HOME"]).resolve() != expected:
        raise RuntimeError("Only the dedicated E2E PIF_HOME is authorized")
    init = call("init")
    doctor = call("doctor")
    path = Path("local/e2e_real/pif_bootstrap.json")
    path.write_text(json.dumps({"init": init, "doctor": doctor}, indent=2))
    path.chmod(0o600)
    assert doctor["sandbox_enforced"]
    print(
        json.dumps(
            {
                "pif_initialized": init["initialized"],
                "sandbox_enforced": True,
                "backend": doctor["backend"],
                "production_ready_claim": False,
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__}), flush=True)
        raise SystemExit(1)
