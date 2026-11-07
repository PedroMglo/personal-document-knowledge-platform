"""Fresh checkpoint of all active QA domains, including both model comparisons.

Reuses the reviewed cold-restore mechanism. Docker quiesce/copy/native PG18
dump/restore remain explicit operator steps. Earlier checkpoints are preserved.
"""

import json
import os
import shutil
import sys

import yaml

from knowledge.config import Domain, Registry
from knowledge.db import connection
from scripts import e2e_private_restore_v2 as previous
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/restore_drill_v3"
PREFIX = "restore_20261101c_"


def main():
    os.umask(0o077)
    configure()
    previous.DIRECTORY, previous.PREFIX = DIRECTORY, PREFIX
    previous.main()
    stage = sys.argv[1]
    if stage == "baseline":
        path = DIRECTORY / "state.private.json"
        state = json.loads(path.read_text())
        registry = Registry.load()
        with connection(os.environ[registry.control_dsn_env]) as conn:
            configurations = conn.execute("SELECT configuration FROM domains WHERE enabled=true ORDER BY id").fetchall()
        registry = registry.model_copy(update={"domains": [Domain.model_validate(row["configuration"]) for row in configurations]})
        source = DIRECTORY / "source"
        configuration = source / "configuration"
        for domain in registry.domains:
            if domain.database not in state["original_databases"]:
                assert len((PREFIX + domain.database).encode()) <= 63
                state["original_databases"].append(domain.database)
                state["restored_databases"][domain.database] = PREFIX + domain.database
                state["before_sql"][domain.database] = previous.drill.counts(domain.database)
                (source / "database_exports" / (domain.database + ".dump")).touch(mode=0o600)
        (configuration / "combined-registry.yaml").write_text(yaml.safe_dump(registry.model_dump(), allow_unicode=True))
        (configuration / "combined-registry.yaml").chmod(0o600)
        native = ROOT / "local/e2e_real/generic_native.private.json"
        shutil.copy2(native, configuration / native.name)
        state["model_states"] = {}
        for key in ["gemma4", "qwen3-vl"]:
            name = "model-" + key + ".private.json"
            shutil.copy2(ROOT / "local/e2e_real/model-document" / key / "state.private.json", configuration / name)
            state["model_states"][key] = name
        # Private evaluation evidence is encrypted; never include model weights,
        # virtualenvs, previous backup directories or the original input folder.
        evidence = source / "evaluation_evidence"
        evidence.mkdir(mode=0o700)
        for name in ["model-document", "visual-probe", "candidate-transport"]:
            shutil.copytree(ROOT / "local/e2e_real" / name, evidence / name,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        releases = source / "pif_releases"
        releases.mkdir(mode=0o700)
        for name in ["release-0.4.1.json", "personal_ingestion_framework-0.4.1-py3-none-any.whl", "pif_sdk-0.3.2-py3-none-any.whl"]:
            shutil.copy2(ROOT / "local/pif-releases" / name, releases / name)
        model_metadata = source / "model_metadata"
        shutil.copytree(ROOT / "local/models/download-status", model_metadata)
        state.update(active_domains=len(registry.domains), restore_version=3,
                     model_weights_included=False, original_input_folder_included=False)
        save(path, state)
        print(json.dumps({"stage": "all_active_domains_baseline", "databases": len(state["original_databases"]),
                          "domains": len(registry.domains), "private_evidence_encrypted_with_snapshot": True,
                          "existing_postgresql_only": True}), flush=True)
    elif stage == "configure":
        path = DIRECTORY / "paperless.runtime.private.env"
        path.write_text(path.read_text().replace("pdkp-restore-v2-broker", "pdkp-restore-v3-broker"))
        path.chmod(0o600)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "local/e2e_real/restore_v3_error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
