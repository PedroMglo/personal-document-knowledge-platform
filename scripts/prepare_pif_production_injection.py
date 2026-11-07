"""Prepare minimum private connection/worker inputs for the authorized PIF owner.

Only metadata is read from Paperless. No source permissions, documents, PIF
registry or SQL are changed. No control/migration identity is shared with PIF.
"""

import hashlib
import json
import os
import shutil
from pathlib import Path

from jsonschema import Draft202012Validator
from psycopg.conninfo import make_conninfo

from knowledge.config import Registry
from knowledge.paperless import Paperless
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT

DIRECTORY = ROOT / "local/production/pif-injection-20261104"


def main():
    os.umask(0o077)
    if DIRECTORY.exists():
        raise ValueError("Preserve the existing handoff; create an explicitly reviewed new version")
    registry = Registry.load(ROOT / "local/production/domains.yaml")
    app = json.loads((ROOT / "local/production/app-preparation.private.json").read_text())
    database = json.loads((ROOT / "local/production/database-application.private.json").read_text())
    admin_values = json.loads((ROOT / "local/paperless.lab.json").read_text())
    reader = Paperless("http://127.0.0.1:18080", admin_values["PAPERLESS_ADMIN_TOKEN"])
    try:
        tag_ids = {value: key for key, value in reader.tags().items()}
        document_types = [None, *sorted(row["id"] for row in reader.objects("document_types"))]
    finally:
        reader.close()
    schema_path = Path("/home/pmglo/_projects/personal-ingestion-framework-v0.2/contracts/connection-v1.schema.json")
    schema = json.loads(schema_path.read_text())
    bundle = ROOT / "contracts/pif-onboarding-v2"
    manifest = json.loads((bundle / "manifest.json").read_text())
    DIRECTORY.mkdir(mode=0o700)
    worker_values, connections, mount_inputs = {}, [], {}
    for domain in registry.domains:
        assert domain.id in {"home", "personal"}
        reviewed = manifest["domains"][domain.id]
        prefix = "PDKP_" + domain.id.upper()
        source_ref = prefix + "_SOURCE_TOKEN"
        sink_ref = prefix + "_WRITER_DSN"
        worker_values[source_ref] = app["accounts"]["sync"]["token"]
        role = "pdkp_" + domain.id + "_pif_writer"
        tls = DIRECTORY / "tls" / domain.id
        tls.mkdir(mode=0o700, parents=True)
        for name in ["ca.crt", "tls.crt", "tls.key"]:
            source = ROOT / "local/production/tls" / role / name
            assert source.is_file() and not source.is_symlink()
            shutil.copyfile(source, tls / name)
            (tls / name).chmod(0o600)
        container_tls = "/run/knowledge/production/tls/" + domain.id
        worker_values[sink_ref] = make_conninfo(
            host="postgres.localhost", hostaddr="127.0.0.1", port=5432, dbname=domain.database,
            user=role, password=database["passwords"][role], sslmode="verify-full",
            sslrootcert=container_tls + "/ca.crt", sslcert=container_tls + "/tls.crt", sslkey=container_tls + "/tls.key")
        source = {
            "url": "http://127.0.0.1:18080", "scope": "technical", "classification": "technical",
            "required_tags": [tag_ids[name] for name in [*domain.route.require_all_tags, domain.route.approval_tag]],
            "blocked_tags": [tag_ids[name] for name in domain.route.deny_any_tags],
            "allowed_owners": domain.route.approved_owner_ids, "allowed_document_types": document_types,
            "api_version": 10, "content_mode": "archive_pages", "max_archive_bytes": 67108864,
            "max_pdf_pages": 200, "pdf_timeout_seconds": 120, "pdf_memory_mb": 512,
        }
        llm = {key: value for key, value in reviewed["extraction_provider_policy"].items()
               if key in {"model", "model_digest", "require_gpu", "num_gpu", "context_tokens", "max_output_tokens", "timeout_seconds", "max_records"}}
        llm.update(provider="ollama", endpoint="http://127.0.0.1:11435")
        embedding = {key: value for key, value in reviewed["embedding_document_policy"].items()
                     if key in {"model", "model_digest", "dimensions", "require_gpu", "num_gpu", "timeout_seconds"}}
        embedding.update(provider="ollama", endpoint="http://127.0.0.1:11435")
        datasets = json.loads((bundle / (domain.id + ".datasets.json")).read_text())
        for driver, config in [("paperless", source), ("postgres", {"mode": "write", "datasets": datasets}),
                               ("llm", llm), ("embedding", embedding)]:
            value = {"api_version": "pif/connection/v1", "kind": "connection",
                     "ref": reviewed["refs"][driver], "driver": driver, "active": True, "config": config}
            if driver in {"paperless", "postgres"}:
                value["secret_ref"] = "env:" + (source_ref if driver == "paperless" else sink_ref)
            Draft202012Validator(schema).validate(value)
            filename = domain.id + "." + driver + ".connection.private.json"
            save(DIRECTORY / filename, value)
            connections.append({"project": reviewed["project"], "file": filename,
                                "sha256": hashlib.sha256((DIRECTORY / filename).read_bytes()).hexdigest()})
        mount_inputs[domain.id] = {"host": str(tls), "container": container_tls, "readonly": True}
    assert len(worker_values) == 4 and not any("CONTROL" in key or "MIGRAT" in key for key in worker_values)
    save(DIRECTORY / "worker-values.private.json", worker_values)
    handoff = {"status": "PREPARED_NOT_REGISTERED", "connections": connections,
               "worker_values": "worker-values.private.json", "tls_mounts": mount_inputs,
               "production_registry_changed": False, "source_permissions_changed": False,
               "models_endpoint": "http://127.0.0.1:11435", "migration_or_control_credentials_included": False}
    save(DIRECTORY / "handoff.private.json", handoff)
    print(json.dumps({"status": handoff["status"], "connections": len(connections), "worker_secret_refs": len(worker_values),
                      "tls_identities": 2, "control_or_migration_credentials_shared": False,
                      "source_permissions_changed": False, "sql_or_inference_executed": False}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "local/production/pif-injection-error.private.json", {"error_type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "diagnostics": "private"}))
        raise SystemExit(1) from None
