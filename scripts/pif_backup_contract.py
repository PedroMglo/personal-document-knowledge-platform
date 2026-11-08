"""Pinned consumer of the owner-reviewed PIF coordinated-backup callback."""

import hashlib
import json
import os
from pathlib import Path

from jsonschema import Draft202012Validator

from scripts.daily_production_backup import private_file
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY

PIF = Path("/home/pmglo/_projects/personal-ingestion-framework-v0.2")
PIF_STATE = PIF / ".pif/production"
NATIVE = PIF / "scripts/production_backup.py"
MAINTENANCE = PIF / "scripts/production_maintenance.py"
PYTHON = PIF / ".venv/bin/python"
SCHEMA = ROOT / "contracts/pif-maintenance-callback-v1.schema.json"
NATIVE_SHA = "5343208d59fa9dbcc8bed23841735be0db73c74dbea6e81988013616dd692282"
MAINTENANCE_SHA = "7d252d46aceefaac282bdbfcbde0a568eae616f4447547500e3234b92e63ab19"
DRAIN_TIMEOUT_SECONDS = 14400
NATIVE_TIMEOUT_SECONDS = 21600
SCHEMA_SHA = "232d3c19198bded3e05d7d6cbc89cc8fb5bc30cf4aa7f0f25a140717eb9c3189"
ADAPTER_SHA = "295bb5e3d3218e96746aa2c15d3d4886357e3ea089c4ecca337ae67a3cc89918"
MODULE_SHA = "0dbc657c73848c46d0458cf57b24186efd76623f52877ef7c89ed5b14e7a76df"
MANIFEST_SHA = "f60167630ef6b50d7df8cbb3ee8c483f7bc3769722b09bfd35d7d29d61549c71"
CLOSURE = ["scripts/daily_production_backup.py", "scripts/production_databases.py",
           "scripts/lab_env.py", "src/knowledge/backup.py", "src/knowledge/config.py"]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def prepare(ref):
    assert ref == "knowledge.daily@1", "Review a new owner-approved callback revision explicitly"
    assert digest(NATIVE) == NATIVE_SHA and digest(MAINTENANCE) == MAINTENANCE_SHA
    assert digest(SCHEMA) == SCHEMA_SHA
    assert digest(ROOT / CLOSURE[0]) == MODULE_SHA
    original = PIF_STATE / "operations/knowledge-daily-callback-v1.json"
    private_file(original)
    assert digest(original) == MANIFEST_SHA
    directory = DIRECTORY / "callbacks"
    directory.mkdir(mode=0o700, exist_ok=True)
    # Retain the earlier untrusted Knowledge proposal; adopt only the producer's
    # exact already-reviewed immutable manifest, not a same-name approximation.
    target = directory / (ref + ".approved.manifest.private.json")
    if target.exists():
        assert target.read_bytes() == original.read_bytes()
    else:
        with target.open("xb") as stream:
            os.chmod(target, 0o600)
            stream.write(original.read_bytes())
    spec = json.loads(target.read_text())
    plan = {"version": 3, "native_script": str(NATIVE), "native_sha256": NATIVE_SHA,
            "native_protocol": "pif-coordinated-backup/1", "maintenance_script": str(MAINTENANCE),
            "maintenance_sha256": MAINTENANCE_SHA, "schema_sha256": SCHEMA_SHA,
            "drain_timeout_seconds": DRAIN_TIMEOUT_SECONDS,
            "native_timeout_seconds": NATIVE_TIMEOUT_SECONDS,
            "callback_origin": "PIF_OWNER_REVIEWED_ADAPTER", "callback_manifest": str(target),
            "callback_manifest_sha256": digest(target), "callback_ref": ref,
            "callback_entrypoint": spec["entrypoint"], "callback_entrypoint_sha256": ADAPTER_SHA,
            "callback_sha256": MODULE_SHA, "closure_sha256": {name: digest(ROOT / name) for name in CLOSURE},
            "core_sha256": "510fb415b0eb67f0fdc6c1a6fcc1f2b4fcf4411aef72a8033f34e5ca5fa61946"}
    validate(plan, require_trusted=True)
    return plan


def validate(plan, *, require_trusted=False):
    assert plan["version"] == 3 and plan["native_protocol"] == "pif-coordinated-backup/1"
    assert plan["native_sha256"] == NATIVE_SHA and plan["maintenance_sha256"] == MAINTENANCE_SHA
    assert plan["drain_timeout_seconds"] == DRAIN_TIMEOUT_SECONDS
    assert plan["native_timeout_seconds"] == NATIVE_TIMEOUT_SECONDS
    assert plan["callback_origin"] == "PIF_OWNER_REVIEWED_ADAPTER"
    entry = PIF_STATE / "operations/callback-artifacts" / ADAPTER_SHA / "knowledge_backup_callback"
    assert plan["callback_entrypoint"] == str(entry) and plan["callback_entrypoint_sha256"] == ADAPTER_SHA
    for path, expected in [(NATIVE, plan["native_sha256"]), (MAINTENANCE, plan["maintenance_sha256"]),
                           (SCHEMA, plan["schema_sha256"]),
                           (Path(plan["callback_manifest"]), plan["callback_manifest_sha256"]),
                           (entry, ADAPTER_SHA)]:
        assert digest(path) == expected, "Reviewed backup contract changed; do not enter maintenance"
    for name, expected in plan["closure_sha256"].items():
        assert digest(ROOT / name) == expected, "Reviewed callback code changed"
    private_file(Path(plan["callback_manifest"]))
    private_file(entry)
    spec = json.loads(Path(plan["callback_manifest"]).read_text())
    Draft202012Validator(json.loads(SCHEMA.read_text())).validate(spec)
    assert spec["callback_ref"] == plan["callback_ref"] and spec["sha256"] == ADAPTER_SHA
    assert spec["entrypoint"] == str(entry) and spec["cwd"] == str(PIF)
    if require_trusted:
        # Only our six-field approved spec; never control DB/credentials/state.
        trusted = PIF_STATE / "operations/callbacks" / (plan["callback_ref"] + ".json")
        private_file(trusted)
        assert json.loads(trusted.read_text()) == spec, "PIF owner must trust the exact reviewed manifest first"
    return spec
