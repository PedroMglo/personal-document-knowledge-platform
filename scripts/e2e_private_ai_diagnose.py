"""One bounded official-provider reproduction; not an E2E/PIF success claim.

Identifies the last request before the failed attempt using hashes only. Private
model output stays in the explicit temporary relay capture, never stdout.
"""

import hashlib
import json
import os
import sys

from pif.connectors import Reader
from pif.llm import dispatch_structured
from pif.storage import canonical
from pif_sdk.processors import ProcessorContext, RecordBatch

from scripts.e2e_pif_prepare import save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    state = json.loads(PRIVATE_STATE.read_text())
    os.environ.update(state["environment"])
    config = ROOT / "local/e2e_real/pif-real-config"
    source = json.loads((config / "paperless_home.json").read_text())
    provider = json.loads((config / "local_llm.json").read_text())
    manifest = json.loads((ROOT / "processors/home_ai/dist/home-ai.json").read_text())
    sys.path.insert(0, str(ROOT / "processors/home_ai"))
    from pif_home_ai import PreparePages

    records = (
        PreparePages()
        .process(
            RecordBatch(Reader(source).snapshot()),
            ProcessorContext(
                project_id=state["project"],
                run_id="local-diagnostic-only",
                arguments=state["pipeline_definition"]["processors"][0]["with"],
            ),
        )
        .records
    )
    log = ROOT / "local/e2e_real/inference_transport.private.jsonl"
    previous = [json.loads(row) for row in log.read_text().splitlines()]
    target = next(row for row in reversed(previous) if row.get("output_tokens") == 2018)
    indexes = []
    for index, row in enumerate(records):
        if row["record_type"] != "home.page.v1":
            continue
        body = {
            "model": provider["config"]["model"],
            "system": manifest["structured_output"]["instructions"],
            "prompt": canonical({"text": row["content"], "context": {}}),
            "format": manifest["structured_output"]["response_schema"],
            "stream": False,
            "think": False,
            "truncate": False,
            "shift": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 4096, "num_ctx": 8192, "num_gpu": 999},
            "keep_alive": "30s",
        }
        digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        if digest == target["request_sha256"]:
            indexes = [index]
            break
    if not indexes:
        raise RuntimeError("Failed request hash not matched; do not guess private text")
    result = {
        "diagnostic_only": True,
        "request_hash_matched": True,
        "record_index": indexes[0],
        "physical_page": records[indexes[0]]["physical_page"],
    }
    try:
        response = dispatch_structured(provider, manifest, records, "content", indexes)
        result.update(provider_status="valid", metrics=response["metrics"])
    except Exception as exc:
        result.update(
            provider_status="failed",
            code=str(exc) if str(exc).replace("_", "").isalnum() else type(exc).__name__,
        )
    latest = [json.loads(row) for row in log.read_text().splitlines()][-1]
    if latest.get("response_artifact"):
        captured = json.loads(
            (ROOT / "local/e2e_real/inference-json" / latest["response_artifact"]).read_text()
        )
        result["validation_errors"] = captured["validation_errors"]
        result["done_reason"] = captured["done_reason"]
    save(ROOT / "local/e2e_real/private_ai_diagnostic.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
