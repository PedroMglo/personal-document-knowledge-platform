"""Static contract checks only; no engine, plugin, SQL or inference execution."""

import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

from scripts.lab_env import ROOT


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    directory = ROOT / "contracts/pif-onboarding-v2"
    manifest = json.loads((directory / "manifest.json").read_text())
    previous = json.loads((ROOT / "contracts/pif-production-onboarding-v1.inventory.json").read_text())
    for name, expected in manifest["files"].items():
        assert digest(directory / name) == expected
    schema_path = Path("/home/pmglo/_projects/personal-ingestion-framework-v0.2/contracts/pipeline-v2.schema.json")
    pipeline_schema = json.loads(schema_path.read_text())
    schema_count = mapping_count = 0
    for name, domain in manifest["domains"].items():
        datasets = json.loads((directory / (name + ".datasets.json")).read_text())
        pipeline = json.loads((directory / (name + ".pipeline.json")).read_text())
        Draft202012Validator(pipeline_schema).validate(pipeline)
        assert hashlib.sha256(json.dumps(pipeline, sort_keys=True).encode()).hexdigest() == domain["template_canonical_sha256"]
        for target in pipeline["targets"]:
            dataset = datasets[target["dataset_ref"]]
            assert set(target["mapping"]) == set(dataset["columns"])
            assert set(target["record_types"]) == set(dataset["record_schemas"])
            assert dataset["partitioning"] == "source"
            for record_type, schema in dataset["record_schemas"].items():
                Draft202012Validator.check_schema(schema)
                assert schema["properties"]["record_type"]["const"] == record_type
                assert set(target["mapping"].values()) <= set(schema["properties"])
                schema_count += 1
            mapping_count += 1
        stem = "home" if name == "home" else "document"
        candidate = previous["processor_candidates"]["home_1_1_0" if name == "home" else "personal_1_1_0"]
        wheel_name = "pdkp_" + stem + "_processors-1.1.0-py3-none-any.whl"
        assert digest(ROOT / domain["release_directory"] / wheel_name) == candidate["sha256"] == domain["wheel_sha256"]
        for step, kind in zip(pipeline["processors"], ["prepare", "ai", "embeddings"], strict=True):
            path = ROOT / domain["release_directory"] / (stem + "-" + kind + ".json")
            assert digest(path) == domain["manifests"][kind]
            release = json.loads(path.read_text())
            assert step["use"] == release["id"] + "@" + release["version"]
            reviewed = next(item for item in candidate["processors"] if item["release"] == step["use"])
            assert reviewed["manifest_sha256"] == digest(path)
            Draft202012Validator(release["args_schema"]).validate(step["with"])
    result = {"status": "PASS", "kind": "static-contract-review-only",
              "manifest_sha256": digest(directory / "manifest.json"),
              "pipeline_schema_sha256": digest(schema_path), "pipelines": 2,
              "record_schemas": schema_count, "target_mappings": mapping_count,
              "processor_arguments": 6, "private_inputs_read": False,
              "runtime_compatibility": "NOT_RUN", "production_applied": False,
              "network_sql_or_inference_executed": False}
    (ROOT / "validation/pif-onboarding-v2-static.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
