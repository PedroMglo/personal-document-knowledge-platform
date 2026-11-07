import json
import os

import pytest

from knowledge.config import Domain, Registry
from knowledge.documentary_review import DocumentaryReview
from knowledge.indexing import index_document
from knowledge.pif_sync import Binding, Bindings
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
        "pif_project": "test",
        "pif_pipeline": "test",
        "pif_target": "materials",
        "extraction_run_id": "synthetic-run",
        "decision": "documentary_confirmed",
    }
    assert DocumentaryReview(**base)
    with pytest.raises(ValueError):
        DocumentaryReview(**base, asset_id="00000000-0000-0000-0000-000000000001")
    with pytest.raises(ValueError):
        DocumentaryReview(
            **{**base, "decision": "rejected"}, finish_id="00000000-0000-0000-0000-000000000001"
        )


def test_pif_binding_requires_private_transport_and_reviewed_project():
    base = {
        "endpoint": "http://127.0.0.1:8765",
        "token_env": "PIF_DOMAIN_TOKEN",
        "paperless_token_env": "PAPERLESS_DOMAIN_TOKEN",
        "project": "synthetic",
        "pipeline_template": {
            "api_version": "pif/pipeline/v2",
            "project_id": "synthetic",
            "processors": [{"with": {}}],
        },
        "processor_release": "knowledge.synthetic@1.0.0",
        "model_revision": "a" * 64,
    }
    assert Binding(**base)
    with pytest.raises(ValueError):
        Binding(**{**base, "endpoint": "http://192.0.2.1:8765"})
    with pytest.raises(ValueError):
        Binding(**{**base, "project": "another"})
    with pytest.raises(ValueError):
        Bindings(version=2, domains={})


@pytest.mark.parametrize("profile", ["paperless-archive-pages-ai-v1", "paperless-original-pages-ai-v1"])
def test_archive_ai_profile_never_silently_uses_legacy_local_indexer(profile):
    registry = Registry.load("config/domains.example.yaml")
    domain = Domain.model_validate(
        {**registry.domains[0].model_dump(), "processing_profile": profile}
    )
    assert Registry.model_validate({**registry.model_dump(), "domains": [domain]})
    with pytest.raises(ValueError, match="fallback is forbidden"):
        index_document(domain, None)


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


def test_legacy_restore_cannot_start_another_postgresql():
    from scripts.lab_full_restore import run

    with pytest.raises(RuntimeError, match="Legacy second-server restore retired"):
        run()


def test_returning_to_previous_domain_snapshot_gets_a_fresh_dispatch():
    from knowledge.pif_sync import dispatch_key

    key_a, _ = dispatch_key("a" * 64, None)
    first = {"snapshot_fingerprint": "a" * 64, "idempotency_key": key_a}
    assert dispatch_key("a" * 64, first) == (key_a, first)
    key_b, _ = dispatch_key("b" * 64, first)
    second = {"snapshot_fingerprint": "b" * 64, "idempotency_key": key_b}
    key_a_again, cached = dispatch_key("a" * 64, second)
    assert key_a_again != key_a and cached is None
    # A crash before persisting the new dispatch must recreate the same key.
    assert dispatch_key("a" * 64, second)[0] == key_a_again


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
