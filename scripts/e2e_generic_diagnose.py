"""Read-only official-provider diagnostic, synthetic domain only; not E2E proof."""

import json
import os
import sys

from pif.connectors import Reader
from pif.llm import dispatch_structured, structured_batch
from pif_sdk.processors import ProcessorContext, RecordBatch

from knowledge.config import Domain
from knowledge.db import connection
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    directory = ROOT / "local/e2e_real/pif-generic-config"
    source = json.loads((directory / "paperless_generic.json").read_text())
    provider = json.loads((directory / "local_llm.json").read_text())
    manifest = json.loads((ROOT / "processors/document_ai/dist/document-ai.json").read_text())
    with connection(Domain.model_validate(state["domain"]).dsn()) as conn:
        rows = conn.execute("SELECT * FROM documents.sources WHERE state='pending'").fetchall()
    refs = {
        str(row["paperless_id"]): {
            "source_uuid": str(row["id"]),
            "content_fingerprint": row["content_fingerprint"],
            "metadata_revision": row["metadata_revision"],
        }
        for row in rows
    }
    sys.path.insert(0, str(ROOT / "processors/document_ai"))
    from pif_document_ai import Prepare

    records = (
        Prepare()
        .process(
            RecordBatch([row for row in Reader(source).snapshot() if str(row["id"]) in refs]),
            ProcessorContext(
                project_id=state["project"],
                run_id="diagnostic-only",
                arguments={"source_refs": refs, "single_page_only": True},
            ),
        )
        .records
    )
    result = {"diagnostic_only": True, "synthetic_only": True, "input_records": len(records)}
    try:
        response = dispatch_structured(provider, manifest, records, "content", list(range(len(records))))
        result.update(provider_status="valid", metrics=response["metrics"])
    except Exception as exc:
        value = str(exc)
        result.update(
            provider_status="failed",
            error_type=type(exc).__name__,
            code=value if value.replace("_", "").isalnum() else "private_diagnostic",
        )
        save(
            ROOT / "local/e2e_real/generic_diagnostic_error.private.json",
            {"type": type(exc).__name__, "error": value},
        )
        # Synthetic-only diagnosis of the supervised runner's opaque error.
        # Does not alter the production runner, its limits, or any database.
        try:
            structured_batch(provider, manifest, records, "content", list(range(len(records))))
            result["inline_diagnostic"] = "valid"
        except Exception as detail:
            code = str(detail)
            result["inline_diagnostic"] = code if code.replace("_", "").isalnum() else type(detail).__name__
    save(ROOT / "local/e2e_real/generic_diagnostic.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
