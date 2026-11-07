"""Export explicitly selected validation metadata, never document content.

Does not copy audits, answers, excerpts, source IDs, credentials or raw runtime
configuration. This summary is not a release certificate.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from scripts.lab_env import ROOT


def read(path):
    return json.loads((ROOT / path).read_text())


def fields(value, names):
    result = {name: value[name] for name in names if name in value}
    assert all(isinstance(item, (str, int, float, bool, type(None))) for item in result.values())
    return result


def pointed(path, filename):
    directory = Path(read(path)["directory"])
    assert directory.resolve().is_relative_to(ROOT / "local")
    return json.loads((directory / filename).read_text())


def main():
    result = {"kind": "sanitized-validation-summary", "release_certification": False,
              "generated_utc": datetime.now(timezone.utc).isoformat(), "office": {}}
    for cohort in ["office-pif-050", "office-pif-050-qwen35", "office-pif-050-qwen8-v111"]:
        value = read("local/e2e_real/" + cohort + "/result.json")
        summary = fields(value, ["status", "pif_run_id", "model", "model_revision", "processor_version",
                                 "llm_calls", "local_gpu_verified", "formats_with_validated_facts",
                                 "same_inputs_repeated", "production_archive_modified"])
        summary["formats"] = {kind: fields(value["formats"][kind],
                                          ["status", "chunks", "vectors", "dimension", "facts"])
                              for kind in ["docx", "xlsx", "pptx", "odt", "eml"]}
        result["office"][cohort] = summary
    value = pointed("local/e2e_real/office-pif-050-qwen8-v111/consumption.latest.private.json", "result.json")
    consumption = fields(value, ["status", "rest", "mcp_stdio", "tools", "anonymous_denied",
                                 "cross_domain_denied", "semantic_hybrid", "mcp_local_gpu_rag",
                                 "sql_values_unchanged", "no_new_pif_execution"])
    consumption["rag_cases"] = {kind: fields(value["rag_cases"][kind],
        ["status", "answer_state", "citations", "generation_calls", "local_gpu"])
        for kind in ["docx", "xlsx", "pptx", "odt", "eml", "unknown"]}
    result["office_consumption"] = consumption
    result["namespace_guard"] = fields(read("local/e2e_real/source050-deferred-20261103/namespace-guard.json"),
        ["status", "foreign_namespace_denied", "pending_content_hidden", "injected_qa_row_removed",
         "source_reactivated", "new_inference_calls"])
    result["restored_queries"] = fields(read("local/e2e_real/restore_drill_v4/knowledge-query-check/result.json"),
        ["status", "all_restored_table_value_hashes_unchanged", "pif_controls_executed", "production_changed"])
    result["production_image"] = fields(pointed("local/production/application-image.latest.private.json",
        "result.private.json"), ["status", "image", "source_hashes_match", "credentials_and_https_preserved",
                                "pif_started", "migrations_applied", "paperless_restarted"])
    result["configuration_backup"] = fields(pointed("local/production/configuration-backup.latest.private.json",
        "result.private.json"), ["status", "kind", "archive", "files", "sha256", "sandisk_sha256_matches",
                                "full_database_backup_repeated", "recovery_key_copied"])
    directory = ROOT / "validation"
    directory.mkdir(exist_ok=True)
    (directory / "current.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"status": "EXPORTED", "content_included": False, "receipt": "validation/current.json"}))


if __name__ == "__main__":
    main()
