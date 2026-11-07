"""Create an immutable P2 extension from public contracts; no private inputs.

Never invokes PIF, SQL, containers or inference. Preserves the reviewed v1.
"""

import hashlib
import json
import shutil

from knowledge.pif_templates import pipeline_template, typed_destinations
from scripts.lab_env import ROOT

REVIEWED_V1 = "a5608d6830ad4d60ed63c2b73c37b26321dde087150b202c17ddbc6b2b831916"
EXTRACTION_MODEL_DIGEST = "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True).encode()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode()


def sql_metadata(dataset):
    types = {
        "id": "uuid", "source_id": "uuid", "chunk_id": "uuid", "entity_id": "uuid",
        "chunk_no": "integer", "page_no": "integer", "physical_page": "integer",
        "paperless_document_id": "bigint", "evidence_start": "integer", "evidence_end": "integer",
        "embedding": "vector", "payload": "jsonb", "proposed_data": "jsonb", "evidence": "jsonb",
        "provenance_available": "boolean",
    }
    columns = {name: {"sql_type": types.get(name, "text")} for name in dataset["columns"]}
    for name in ["pif_project", "pif_pipeline", "pif_target", "pif_source"]:
        columns[name] = {"sql_type": "text", "provided_by": "PIF router"}
    if dataset["table"] == "chunks":
        key = ["id"]
    elif dataset["table"] == "chunk_embeddings":
        key = ["chunk_id", "model_key"]
    elif dataset["table"] == "proposals":
        key = ["id"]
    else:
        key = ["record_type", "pif_project", "pif_pipeline", "pif_target", "entity_id"]
    return {"columns": columns, "primary_key": key,
            "dimension_typmod_fixed": False if dataset["vector_columns"] else None,
            "embedding_dimension_policy": "1024 via search.embedding_models and embedding_dimension trigger"
            if dataset["vector_columns"] else None,
            "constraints_and_guards": "Review ordered public DDL reference; not live introspection"}


def freeze_home_release():
    source = ROOT / "processors/home_ai/dist"
    target = ROOT / "processors/home_ai/releases/1.1.0"
    names = ["pdkp_home_processors-1.1.0-py3-none-any.whl", "home-prepare.json", "home-ai.json", "home-embeddings.json"]
    if all((target / name).is_file() for name in names):
        source = target  # Source handoffs include immutable releases, not dist/.
    target.mkdir(parents=True, exist_ok=True)
    for name in names:
        body = (source / name).read_bytes()
        path = target / name
        if path.exists() and path.read_bytes() != body:
            raise ValueError("Refuse to change immutable processor release bytes")
        if not path.exists():
            path.write_bytes(body)
    lock = target / "requirements.lock"
    source_lock = ROOT / "processors/home_ai/requirements.lock"
    if lock.exists() and lock.read_bytes() != source_lock.read_bytes():
        raise ValueError("Refuse to change an immutable processor lock")
    if not lock.exists():
        shutil.copyfile(source_lock, lock)
    return target


def main():
    source = ROOT / "contracts/pif-production-onboarding-v1.inventory.json"
    body = source.read_bytes()
    if sha(body) != REVIEWED_V1:
        raise ValueError("Reviewed v1 inventory changed; a new review is required")
    old = json.loads(body)
    output = ROOT / "contracts/pif-onboarding-v2"
    if output.exists():
        raise ValueError("Preserve this review bundle; choose a new version for changed bytes")
    files, domains = {}, {}
    home_release = freeze_home_release()
    for identifier in ["home", "personal"]:
        domain = old["domains"][identifier]
        package = "home_ai" if identifier == "home" else "document_ai"
        schemas = json.loads((ROOT / "processors" / package / "record-schemas.json").read_text())
        datasets, targets = typed_destinations(domain["adapter"], schemas, domain["proposed_connection_refs"]["postgres"])
        hashes = {name: sha(canonical(value)) for name, value in datasets.items()}
        if hashes != {name: value["contract_sha256"] for name, value in domain["targets"].items()}:
            raise ValueError("Public contracts differ from reviewed hashes; do not infer permissive schemas")
        template = pipeline_template(domain, targets, version="1.1.0")
        files[identifier + ".datasets.json"] = encoded(datasets)
        files[identifier + ".pipeline.json"] = encoded(template)
        files[identifier + ".sql-metadata.json"] = encoded({name: sql_metadata(value) for name, value in datasets.items()})
        migration_directory = ROOT / "db" / ("migrations" if identifier == "home" else "generic")
        migrations = sorted(migration_directory.glob("*.sql"))
        files[identifier + ".ddl-reference.sql"] = (
            b"-- REFERENCE ONLY: existing migrations, not new authorized SQL. DO NOT APPLY as a combined script.\n" +
            b"\n".join(("-- Source: " + str(path.relative_to(ROOT)) + " SHA256=" + sha(path.read_bytes()) + "\n").encode()
                       + path.read_bytes() for path in migrations))
        release_dir = home_release if identifier == "home" else ROOT / "processors/document_ai/releases/1.1.0"
        stem = "home" if identifier == "home" else "document"
        manifests = {name: json.loads((release_dir / (stem + "-" + name + ".json")).read_text())
                     for name in ["prepare", "ai", "embeddings"]}
        extraction_schema = manifests["ai"]["structured_output"]["response_schema"]
        domains[identifier] = {
            "project": domain["proposed_project"], "refs": domain["proposed_connection_refs"],
            "database": domain["database"], "writer_role": domain["writer_role"],
            "pipeline_revision": template["revision"], "template_canonical_sha256": sha(canonical(template)),
            "dataset_contract_sha256": hashes,
            "selected_for_compatibility_review_only": [step["use"] for step in template["processors"]],
            "release_directory": str(release_dir.relative_to(ROOT)),
            "manifests": {name: sha((release_dir / (stem + "-" + name + ".json")).read_bytes()) for name in manifests},
            "wheel_sha256": manifests["ai"]["artifact"]["sha256"],
            "source_refs_materialization": "Only processors[0].with.source_refs is populated from authorized current metadata; revision stays 1 in ephemeral mode",
            "submission_mode": "ephemeral", "ttl_seconds": 3600,
            "runner_scopes": ["catalog:read", "runs:read", "runs:write"],
            "proposed_verification_identity": {
                "scopes": ["runs:read", "audit:read"], "project": domain["proposed_project"],
                "connection_refs": list(domain["proposed_connection_refs"].values()),
                "reason": "Activation requires inference and delivery audit proof", "issued": False,
                "authorization": "Owner decision required; audit exposes this project, not connection-filtered"},
            "extraction_provider_policy": {
                "model": "qwen3:8b", "model_digest": "sha256:" + EXTRACTION_MODEL_DIGEST,
                "require_gpu": True, "num_gpu": 999, "context_tokens": 8192, "max_output_tokens": 4096,
                "timeout_seconds": 1800, "max_records": 256,
                "response_schema_sha256": sha(canonical(extraction_schema)),
                "instructions_source": str((release_dir / (stem + "-ai.json")).relative_to(ROOT)),
                "transport": "PENDING_APPROVED_RUNTIME", "serial_model_loading": "required"},
            "embedding_document_policy": {
                "model": domain["embedding"]["model"], "model_digest": "sha256:" + domain["embedding"]["revision"],
                "dimensions": 1024, "require_gpu": True, "num_gpu": 999,
                "document_prefix": "", "query_prefix_is_not_document_prefix": True,
                "timeout_seconds": 300, "transport": "PENDING_APPROVED_RUNTIME"},
            "format_policy": "Complete eligible scan; missing archive hides source but preserves PIF rows, blocks entire submission without truncating manifest; confirmed revocation still wins",
            "record_schemas_count": sum(len(value["record_schemas"]) for value in datasets.values()),
        }
    manifest = {"kind": "sanitized-pif-onboarding-extension", "version": 2,
                "status": "REVIEW_REQUIRED_NOT_AUTHORIZED", "reviewed_v1_sha256": REVIEWED_V1,
                "private_inputs_read": False, "sql_network_inference_executed": False,
                "candidate_runtime_execution": "NOT_RUN", "consumer_changes_deployed": False,
                "staging": False, "domains": domains,
                "files": {name: sha(value) for name, value in files.items()}}
    output.mkdir()
    for name, data in files.items():
        (output / name).write_bytes(data)
    (output / "manifest.json").write_bytes(encoded(manifest))
    print(json.dumps({"status": manifest["status"], "domains": 2, "datasets": 12,
                      "record_schemas": 12, "files": len(files) + 1,
                      "manifest_sha256": sha((output / "manifest.json").read_bytes()),
                      "previous_contract_hashes_match": True, "private_inputs_read": False}))


if __name__ == "__main__":
    main()
