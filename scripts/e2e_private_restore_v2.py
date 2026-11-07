"""Fresh six-database checkpoint, including the generic domain and PIF0.4 state.

Only prepares/verifies private artifacts on the existing project cluster. Docker
stop/copy/native dump/restore remain explicit operator steps, never hidden here.
The earlier five-database checkpoint is preserved untouched.
"""

import json
import os
import shutil
import sys

import yaml

from knowledge.config import Registry
from scripts import e2e_private_restore as drill
from scripts.e2e_generic_prepare import STATE as GENERIC_STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/restore_drill_v2"
PREFIX = "restore_20261101b_"


def main():
    os.umask(0o077)
    configure()
    drill.DIRECTORY = DIRECTORY
    drill.STATE = DIRECTORY / "state.private.json"
    drill.PREFIX = PREFIX
    if len(sys.argv) > 1 and sys.argv[1] == "baseline":
        drill.baseline()
        state = json.loads(drill.STATE.read_text())
        generic = json.loads(GENERIC_STATE.read_text())
        database = generic["database"]
        state["original_databases"].append(database)
        state["restored_databases"][database] = PREFIX + database
        state["app_role"] = PREFIX + "paperless_app"
        state["reader_prefix"] = PREFIX + "reader_"
        source = DIRECTORY / "source"
        configuration = source / "configuration"
        shutil.copy2(GENERIC_STATE, configuration / GENERIC_STATE.name)
        registry = Registry.model_validate(generic["registry"])
        path = configuration / "combined-registry.yaml"
        path.write_text(yaml.safe_dump(registry.model_dump(), allow_unicode=True))
        path.chmod(0o600)
        # Reproducible source/configuration, explicitly excluding data and caches.
        code = source / "platform_code"
        code.mkdir(mode=0o700)
        for name in [
            "src",
            "db",
            "web",
            "contracts",
            "deploy",
            "vendor",
            "scripts",
            "config",
            "docs",
            "processors",
            "tests",
        ]:
            shutil.copytree(
                ROOT / name,
                code / name,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "build", "dist", "*.egg-info"),
            )
        for name in ["pyproject.toml", "uv.lock", "Makefile", "README.md", "E2E_VALIDATION_REPORT.md", ".dockerignore", ".gitignore"]:
            shutil.copy2(ROOT / name, code / name)
        (source / "pif_control").mkdir(mode=0o700)
        for name in state["original_databases"]:
            assert len((PREFIX + name).encode()) <= 63
            path = source / "database_exports" / (name + ".dump")
            path.touch(mode=0o600)
        state["combined_registry"] = True
        save(drill.STATE, state)
        print(
            json.dumps(
                {
                    "stage": "six_database_baseline",
                    "databases": len(state["original_databases"]),
                    "code_allowlist": True,
                    "pif_backup_required": True,
                }
            ),
            flush=True,
        )
        return
    drill.main()
    if len(sys.argv) > 1 and sys.argv[1] == "configure":
        path = DIRECTORY / "paperless.runtime.private.env"
        content = path.read_text().replace("redis://pdkp-restore-broker:", "redis://pdkp-restore-v2-broker:")
        # This drill uses the verified Portuguese-data image. Installing language
        # packages at startup races Paperless checks and needs external access.
        content = content.replace("PAPERLESS_OCR_LANGUAGES=por\n", "PAPERLESS_OCR_LANGUAGES=\n")
        path.write_text(content)
        path.chmod(0o600)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/restore_v2_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "restore_v2_error.private.json",
                }
            )
        )
        raise SystemExit(1)
