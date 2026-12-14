import json
import os
from pathlib import Path

import pytest

from knowledge.api import create_app
from knowledge.config import Registry
from knowledge.documentary_review import IndexedDocumentaryReview
from knowledge.runtime_secrets import load_runtime_secrets


def test_private_runtime_secret_and_loader_controls(tmp_path, monkeypatch):
    path = tmp_path / "runtime.json"
    path.write_text(json.dumps({"KNOWLEDGE_TEST_SYNTHETIC": "fixture"}))
    path.chmod(0o600)
    monkeypatch.setenv("KNOWLEDGE_RUNTIME_ENV_FILE", str(path))
    load_runtime_secrets()
    assert os.environ["KNOWLEDGE_TEST_SYNTHETIC"] == "fixture"
    monkeypatch.delenv("KNOWLEDGE_TEST_SYNTHETIC")
    path.chmod(0o644)
    with pytest.raises(ValueError):
        load_runtime_secrets()
    path.chmod(0o600)
    path.write_text(json.dumps({"LD_PRELOAD": "synthetic-invalid"}))
    with pytest.raises(ValueError):
        load_runtime_secrets()


def test_documentary_review_requires_compatible_explicit_link():
    base = {
        "record_type": "home.material.v1",
        "index_batch_id": "00000000-0000-0000-0000-000000000002",
        "decision": "documentary_confirmed",
    }
    assert IndexedDocumentaryReview(**base)
    with pytest.raises(ValueError):
        IndexedDocumentaryReview(**base, asset_id="00000000-0000-0000-0000-000000000001")
    with pytest.raises(ValueError):
        IndexedDocumentaryReview(
            **{**base, "decision": "rejected"}, finish_id="00000000-0000-0000-0000-000000000001"
        )


def test_documentary_review_schema_requires_airflow_generation_by_default(monkeypatch):
    registry = Registry.load("config/domains.example.yaml")
    monkeypatch.delenv("KNOWLEDGE_INDEX_ORCHESTRATOR", raising=False)
    live = create_app(registry).openapi()
    published = json.loads(Path("contracts/knowledge-api-v1.openapi.json").read_text())
    assert published["paths"] == live["paths"]
    native = live["components"]["schemas"]["IndexedDocumentaryReview"]
    assert published["components"]["schemas"]["IndexedDocumentaryReview"] == native
    assert "index_batch_id" in native["required"]
    assert {"pif_project", "pif_pipeline", "pif_target", "extraction_run_id"}.isdisjoint(native["properties"])
    monkeypatch.setenv("KNOWLEDGE_INDEX_ORCHESTRATOR", "legacy")
    with pytest.raises(ValueError, match="Unknown Knowledge index orchestrator"):
        create_app(registry)


def test_rag_evidence_window_preserves_original_technical_text():
    from knowledge.answers import evidence_window

    text = "Introdução sintética. " * 100 + "AQS: SYN-PT-42 — água quente.\n" + "Apêndice sintético. " * 100
    window = evidence_window(text, "Qual é o sistema de AQS documentado?", size=400)
    assert window in text and len(window) == 400 and "SYN-PT-42" in window


def test_mcp_tailnet_origins_keep_rebinding_protection(monkeypatch):
    from knowledge.mcp_server import transport_policy

    monkeypatch.setenv("KNOWLEDGE_MCP_PUBLIC_ORIGINS", '["https://synthetic.example.ts.net:8446"]')
    settings = transport_policy()
    assert (
        settings.enable_dns_rebinding_protection and "synthetic.example.ts.net:8446" in settings.allowed_hosts
    )
    for value in ['["https://example.com"]', '["https://*.ts.net"]']:
        monkeypatch.setenv("KNOWLEDGE_MCP_PUBLIC_ORIGINS", value)
        with pytest.raises(ValueError):
            transport_policy()


def test_fixture_bootstrap_refuses_archives_with_non_fixture_documents():
    from scripts.lab_paperless import require_synthetic_archive

    require_synthetic_archive([{"title": "Acceptance synthetic home"}])
    with pytest.raises(RuntimeError, match="contains other documents"):
        require_synthetic_archive([{"title": "Non-fixture synthetic title"}])


def test_all_ollama_checks_require_numeric_loopback_without_credentials(monkeypatch):
    from knowledge.local_ai import LocalAIUnavailable, ollama_base

    monkeypatch.setenv("PDKP_ENDPOINT_TEST", "http://127.0.0.1:11435/")
    assert ollama_base("PDKP_ENDPOINT_TEST") == "http://127.0.0.1:11435"
    for value in [
        "https://example.com",
        "http://localhost:11434",
        "http://127.0.0.1:11434/path",
        "http://user:secret@127.0.0.1:11434",
        "http://127.0.0.1:99999",
        "http://127.0.0.1:11434?redirect=cloud",
    ]:
        monkeypatch.setenv("PDKP_ENDPOINT_TEST", value)
        with pytest.raises(LocalAIUnavailable):
            ollama_base("PDKP_ENDPOINT_TEST")
