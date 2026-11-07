"""SDK contract tests with explicit synthetic batches; no inference claim."""

import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from jsonschema import validate

pytest.importorskip("pif_sdk")
from pif_sdk.processors import (
    EmbeddingBatch,
    ProcessorContext,
    RecordBatch,
    StructuredOutput,
    StructuredOutputBatch,
)

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "pif_home_ai",
    ROOT / "processors/home_ai/pif_home_ai/__init__.py",
    submodule_search_locations=[str(ROOT / "processors/home_ai/pif_home_ai")],
)
plugin = importlib.util.module_from_spec(spec)
sys.modules["pif_home_ai"] = plugin
spec.loader.exec_module(plugin)

TEXT = "Na cozinha, o pavimento documentado é cerâmico, referência SYN-CER-42."
ENTITY = {
    "kind": "material",
    "label": "Pavimento",
    "room": "cozinha",
    "manufacturer": None,
    "model": None,
    "reference": "SYN-CER-42",
    "value": "cerâmico",
    "unit": None,
    "status": "documented",
    "evidence": {"page": 1, "quote": TEXT},
}


def prepared():
    source_uuid = str(uuid4())
    raw = {
        "id": 777777,
        "source_id": "777777:page:2",
        "source_revision": "b" * 64,
        "physical_page": 2,
        "content": TEXT,
    }
    context = ProcessorContext(
        project_id="synthetic-contract",
        run_id="synthetic-run",
        arguments={
            "source_refs": {
                "777777": {
                    "source_uuid": source_uuid,
                    "content_fingerprint": "c" * 64,
                    "metadata_revision": "d" * 64,
                }
            }
        },
    )
    result = plugin.PreparePages().process(RecordBatch([raw]), context)
    return result.records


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
        plugin.PreparePages().process(RecordBatch([row]), context)


def extraction_context(rows, *, wrong_hash=False, output=None):
    item = StructuredOutput(
        record_index=0,
        source_id=rows[0]["source_id"],
        source_revision=rows[0]["source_revision"],
        input_sha256="0" * 64 if wrong_hash else hashlib.sha256(TEXT.encode()).hexdigest(),
        output=output or {"entities": [ENTITY]},
    )
    return ProcessorContext(
        project_id="synthetic-contract",
        run_id="synthetic-run",
        arguments={},
        structured_outputs=StructuredOutputBatch(
            items=[item],
            model_id="synthetic-structured-contract",
            model_revision="sha256:" + "a" * 64,
            metrics={},
        ),
    )


def test_plugin_preserves_pif_lineage_and_separates_sql_identity():
    rows = prepared()
    output = plugin.AIExtractor().process(RecordBatch(rows), extraction_context(rows))
    assert len(output.records) == 2
    assert output.metrics["accepted_records"] == 1 and output.metrics["pending_records"] == 1
    schemas = json.loads((ROOT / "processors/home_ai/record-schemas.json").read_text())
    for row in output.records:
        validate(row, schemas[row["record_type"]])
        assert row["source_id"] == "777777:page:2" and row["source_revision"] == "b" * 64
        assert row["document_source_id"] == rows[0]["document_source_id"]
        assert row["document_fingerprint"] == "c" * 64
    entity = output.records[0]
    assert entity["physical_page"] == 2 and entity["validation_state"] == "proposed"
    assert entity["model_revision"] == "a" * 64
    embedding = EmbeddingBatch(
        vectors=[[1.0] + [0.0] * 1023],
        model_id="synthetic-embedding-contract",
        model_revision="sha256:" + "e" * 64,
        dimensions=1024,
        record_indexes=[1],
    )
    result = plugin.EmbeddingProjection().process(
        RecordBatch(output.records),
        ProcessorContext(
            project_id="synthetic-contract", run_id="synthetic-run", arguments={}, embedding=embedding
        ),
    )
    assert len(result.records) == 3
    for row in result.records:
        validate(row, schemas[row["record_type"]])
        assert row["source_id"] == "777777:page:2"
    assert result.records[-1]["model_key"] == "ollama:synthetic-embedding-contract@" + "e" * 64 + ":1024"


def test_missing_inference_or_wrong_source_hash_fails_closed():
    rows = prepared()
    context = ProcessorContext(project_id="synthetic-contract", run_id="synthetic-run", arguments={})
    with pytest.raises(ValueError, match="authorized_structured_outputs_required"):
        plugin.AIExtractor().process(RecordBatch(rows), context)
    with pytest.raises(ValueError, match="structured_provenance_mismatch"):
        plugin.AIExtractor().process(RecordBatch(rows), extraction_context(rows, wrong_hash=True))


def test_hallucinated_evidence_does_not_become_an_entity():
    rows = prepared()
    entity = {**ENTITY, "evidence": {"page": 1, "quote": "Citação sintética inexistente na origem."}}
    result = plugin.AIExtractor().process(
        RecordBatch(rows), extraction_context(rows, output={"entities": [entity]})
    )
    assert result.metrics["rejected_records"] == 1 and result.metrics["accepted_records"] == 0
    assert [row["record_type"] for row in result.records] == ["home.chunk.v1"]


def test_selected_extraction_keeps_other_pages_searchable_without_inventing_facts():
    rows = prepared()
    other = {
        **rows[0],
        "record_type": "home.chunk.v1",
        "id": str(uuid4()),
        "page_no": 3,
        "content_hash": hashlib.sha256(TEXT.encode()).hexdigest(),
    }
    other = {
        k: v
        for k, v in other.items()
        if k not in {"physical_page", "local_page", "chunk_id", "metadata_revision", "paperless_document_id"}
    }
    output = plugin.AIExtractor().process(RecordBatch([rows[0], other]), extraction_context(rows))
    assert [r["record_type"] for r in output.records] == [
        "home.material.v1",
        "home.chunk.v1",
        "home.chunk.v1",
    ]
    assert output.records[-1] == other
    disabled = ProcessorContext(
        project_id="synthetic-contract",
        run_id="synthetic-no-ai",
        arguments={},
        structured_outputs=StructuredOutputBatch(
            items=[], model_id="unused", model_revision="a" * 64, metrics={}
        ),
    )
    no_ai = plugin.AIExtractor().process(RecordBatch([other]), disabled)
    assert no_ai.records == [other] and no_ai.metrics["accepted_records"] == 0


def test_empty_domain_snapshot_can_retract_its_previous_dataset():
    manifest = json.loads((ROOT / "processors/home_ai/prepare-manifest.json").read_text())
    validate({"source_refs": {}}, manifest["args_schema"])
    context = ProcessorContext(project_id="synthetic", run_id="empty", arguments={"source_refs": {}})
    prepared = plugin.PreparePages().process(RecordBatch([]), context)
    assert prepared.records == []
