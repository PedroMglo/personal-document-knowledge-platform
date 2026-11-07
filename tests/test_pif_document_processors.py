"""Generic SDK contract with explicit synthetic batches, not inference evidence."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from jsonschema import validate

pytest.importorskip("pif_sdk")
from pif_sdk.processors import ProcessorContext, RecordBatch, StructuredOutput, StructuredOutputBatch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "pif_document_ai", ROOT / "processors/document_ai/pif_document_ai/__init__.py"
)
plugin = importlib.util.module_from_spec(spec)
sys.modules["pif_document_ai"] = plugin
spec.loader.exec_module(plugin)

TEXT = "O telescópio Aurora-90 utiliza montagem equatorial."
CLAIM = {
    "subject": "Aurora-90",
    "predicate": "utiliza",
    "value": "montagem equatorial",
    "documentary_status": "documented",
    "evidence": {"page": 2, "quote": TEXT},
}


def test_generic_claim_lineage_and_hallucination_filter():
    context = ProcessorContext(
        project_id="synthetic",
        run_id="synthetic-run",
        arguments={
            "source_refs": {
                "777": {
                    "source_uuid": str(uuid4()),
                    "content_fingerprint": "c" * 64,
                    "metadata_revision": "d" * 64,
                }
            }
        },
    )
    raw = {
        "id": 777,
        "source_id": "777:page:2",
        "source_revision": "b" * 64,
        "physical_page": 2,
        "content": TEXT,
    }
    rows = plugin.Prepare().process(RecordBatch([raw]), context).records
    structured = StructuredOutputBatch(
        items=[
            StructuredOutput(
                record_index=0,
                source_id=raw["source_id"],
                source_revision=raw["source_revision"],
                input_sha256=hashlib.sha256(TEXT.encode()).hexdigest(),
                output={
                    "claims": [
                        CLAIM,
                        {**CLAIM, "value": "fabricado artificialmente"},
                        {**CLAIM, "evidence": {"page": 1, "quote": TEXT}},
                    ]
                },
            )
        ],
        model_id="synthetic-contract",
        model_revision="sha256:" + "a" * 64,
        metrics={},
    )
    result = plugin.Extract().process(
        RecordBatch(rows),
        ProcessorContext(
            project_id="synthetic", run_id="synthetic-run", arguments={}, structured_outputs=structured
        ),
    )
    assert result.metrics["accepted_records"] == 1 and result.metrics["rejected_records"] == 2
    schemas = json.loads((ROOT / "processors/document_ai/record-schemas.json").read_text())
    for row in result.records:
        validate(row, schemas[row["record_type"]])
        assert row["source_id"] == raw["source_id"] and row["source_revision"] == raw["source_revision"]
    fact = result.records[0]
    assert fact["state"] == "proposed" and fact["evidence"]["page"] == 2
    assert fact["evidence"]["model_revision"] == "a" * 64


def test_generic_empty_source_snapshot_supports_retraction():
    result = plugin.Prepare().process(
        RecordBatch([]),
        ProcessorContext(project_id="synthetic", run_id="synthetic", arguments={"source_refs": {}}),
    )
    assert result.records == []


def test_source_context_rejects_another_approved_document():
    context = ProcessorContext(
        project_id="synthetic",
        run_id="synthetic-run",
        batch_scope="source",
        source_id="777",
        source_revision="a" * 64,
        arguments={
            "source_refs": {
                "888": {
                    "source_uuid": str(uuid4()),
                    "content_fingerprint": "c" * 64,
                    "metadata_revision": "d" * 64,
                }
            }
        },
    )
    row = {
        "id": 888,
        "source_id": "888:page:2",
        "source_revision": "b" * 64,
        "physical_page": 2,
        "content": TEXT,
    }
    with pytest.raises(ValueError, match="source_context_document_mismatch"):
        plugin.Prepare().process(RecordBatch([row]), context)
