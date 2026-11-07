"""Consumer regression checks, not a claim of corrected PIF runtime execution."""

import copy
import hashlib
import json
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from pif_sdk import PIFClient, PIFError
from pydantic import ValidationError

from knowledge import pif_sync
from knowledge.config import Registry
from knowledge.paperless import Document, SourceUnavailable


def binding(**changes):
    pipeline = json.loads(Path("contracts/pif-onboarding-v2/home.pipeline.json").read_text())
    values = dict(endpoint="http://127.0.0.1:18766", token_env="TEST_RUNNER",
                  paperless_token_env="TEST_SOURCE", verification_token_env="TEST_VERIFIER",
                  project=pipeline["project_id"], pipeline_template=pipeline,
                  processor_release="knowledge.home-ai@1.1.0", model_revision="a" * 64,
                  submission_mode="ephemeral", ttl_seconds=3600,
                  template_sha256=hashlib.sha256(json.dumps(pipeline, sort_keys=True).encode()).hexdigest())
    values.update(changes)
    return pif_sync.Binding(**values)


def test_ephemeral_uses_run_plan_and_submit_only_with_pinned_ttl_and_key():
    reviewed = binding()
    calls = []

    def respond(request):
        assert request.method == "POST" and request.url.path == "/v1/runs"
        body = json.loads(request.content)
        assert body["source_input"] == {} and body["project_id"] == reviewed.project
        assert body["ttl_seconds"] == 3600 and body["idempotency_key"] == "same-key-1234"
        assert "pipeline_ref" not in body and body["ephemeral"] == reviewed.pipeline_template
        calls.append(body)
        return httpx.Response(200 if body.get("mode") == "plan" else 202,
                              json={"id": "same-run", "state": "queued"})

    with PIFClient(reviewed.endpoint, "synthetic-runner", reviewed.project,
                   transport=httpx.MockTransport(respond)) as client:
        for _ in range(2):
            assert pif_sync.submit_pipeline(client, reviewed, reviewed.pipeline_template, "same-key-1234")["id"] == "same-run"
    assert [row.get("mode", "execute") for row in calls] == ["plan", "execute", "plan", "execute"]


@pytest.mark.parametrize("failure", ["plan-denied", "submit-timeout"])
def test_ephemeral_failure_never_registers_falls_back_or_changes_key(failure):
    reviewed, calls = binding(), []

    def respond(request):
        assert request.url.path == "/v1/runs"
        body = json.loads(request.content)
        calls.append(body)
        if failure == "plan-denied":
            return httpx.Response(403, json={"error": {"code": "forbidden"}})
        if body.get("mode") != "plan":
            raise httpx.ReadTimeout("synthetic timeout")
        return httpx.Response(200, json={"valid": True})

    with PIFClient(reviewed.endpoint, "synthetic", reviewed.project,
                   transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(PIFError):
            pif_sync.submit_pipeline(client, reviewed, reviewed.pipeline_template, "same-key-1234")
    assert len(calls) == (1 if failure == "plan-denied" else 2)
    assert all(row["idempotency_key"] == "same-key-1234" for row in calls)


@pytest.mark.parametrize("change", [{"template_sha256": None}, {"template_sha256": "0" * 64},
                                     {"ttl_seconds": 59}, {"ttl_seconds": 86401}])
def test_binding_rejects_unreviewed_template_or_out_of_range_ttl(change):
    with pytest.raises(ValidationError):
        binding(**change)


def test_format_readiness_is_distinct_from_ocr_deferred_and_revision_sensitive():
    domain = Registry.load("config/domains.ai.example.yaml").domain("home")
    no_archive = Document(1, "Synthetic", "", frozenset(), 1, "", {"has_archive_version": False})
    ready_empty = replace(no_archive, raw={"has_archive_version": True})
    unknown = replace(no_archive, raw={})
    assert pif_sync.missing_required_archive(domain, [no_archive, ready_empty, unknown]) == [no_archive, unknown]
    assert no_archive.metadata_revision != ready_empty.metadata_revision
    domain = domain.model_copy(update={"processing_profile": "paperless-original-pages-ai-v1"})
    assert pif_sync.missing_required_archive(domain, [no_archive]) == []


def scenario(monkeypatch, *, archive=True, enumeration_failure=False):
    registry = Registry.load("config/domains.ai.example.yaml")
    domain = registry.domain("home")
    for name, value in [("TEST_RUNNER", "synthetic-runner"), ("TEST_SOURCE", "synthetic-source"),
                        ("TEST_VERIFIER", "synthetic-verifier"), (registry.control_dsn_env, "control"),
                        (registry.paperless_api_env, "http://127.0.0.1:18080"),
                        (domain.dsn_env, "postgresql://invalid.invalid/" + domain.database)]:
        monkeypatch.setenv(name, value)
    tags = frozenset(["KB/Casa", "Indexacao/Aprovada"])
    docs = {1: Document(1, "Synthetic", "text", tags, 1, "", {"has_archive_version": archive})}
    effects = {"revoked": [], "prepared": [], "routes": [], "activated": [], "tokens": [], "closed": False}

    class Source:
        def __init__(self, *args):
            pass

        def tags(self):
            return {}

        def objects(self, kind):
            if enumeration_failure:
                raise SourceUnavailable("synthetic incomplete listing")
            return [{"id": identifier} for identifier in docs]

        def get_document(self, identifier, tags):
            return docs[identifier]

        def close(self):
            effects["closed"] = True

    @contextmanager
    def connection(dsn):
        def execute(query, params=()):
            if query.startswith("SELECT enabled"):
                return SimpleNamespace(fetchone=lambda: {"enabled": True, "route_revision": 1})
            if query.startswith("SELECT * FROM documents.sources"):
                return [{"paperless_id": 1}, {"paperless_id": 3}]
            if query.startswith("SELECT * FROM pif_dispatches"):
                return SimpleNamespace(fetchone=lambda: None)
            assert query.startswith(("INSERT INTO pif_dispatches", "UPDATE pif_dispatches"))
        yield SimpleNamespace(execute=execute)

    def prepare(registry, domain, document):
        effects["prepared"].append(document.id)
        return pif_sync.PreparedSource("00000000-0000-0000-0000-000000000001", document.id,
                                      document.fingerprint, document.metadata_revision, 1)

    monkeypatch.setattr(pif_sync, "connection", connection)
    monkeypatch.setattr(pif_sync, "Paperless", Source)
    monkeypatch.setattr(pif_sync, "prepare_source", prepare)
    monkeypatch.setattr(pif_sync, "revoke", lambda domain, identifier: effects["revoked"].append(identifier))
    monkeypatch.setattr(pif_sync, "set_route", lambda registry, domain, identifier, state: effects["routes"].append((identifier, state)))
    return registry, domain, effects


def test_missing_archive_blocks_whole_submission_but_confirmed_revocation_wins(monkeypatch):
    registry, domain, effects = scenario(monkeypatch, archive=False)

    def forbidden(*args, **kwargs):
        pytest.fail("A format-pending scan must not submit a truncated PIF snapshot")

    monkeypatch.setattr("pif_sdk.PIFClient", forbidden)
    result = pif_sync._reconcile_pif_domain(registry, domain, binding())
    assert result == {"processed": 0, "pending_pif_runs": 0, "pending_sources": 1}
    assert effects["prepared"] == [1] and effects["revoked"] == [3]
    assert effects["routes"] == [(3, "revoked")] and effects["closed"]


def test_incomplete_enumeration_cannot_revoke_or_mark_format_pending(monkeypatch):
    registry, domain, effects = scenario(monkeypatch, archive=False, enumeration_failure=True)
    with pytest.raises(SourceUnavailable):
        pif_sync._reconcile_pif_domain(registry, domain, binding())
    assert effects["revoked"] == effects["prepared"] == [] and effects["closed"]


def test_success_uses_separate_verifier_without_audit_scope_on_runner(monkeypatch):
    registry, domain, effects = scenario(monkeypatch)
    original = binding()
    immutable_template = copy.deepcopy(original.pipeline_template)

    class Client:
        def __init__(self, endpoint, token, project, **kwargs):
            self.token = token
            effects["tokens"].append(token)

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def request(self, method, path, body):
            assert self.token == "synthetic-runner" and path == "/v1/runs" and body["mode"] == "plan"

        def submit(self, **kwargs):
            assert self.token == "synthetic-runner" and "ephemeral" in kwargs
            assert kwargs["ephemeral"]["revision"] == immutable_template["revision"]
            return {"id": "synthetic-run", "state": "succeeded"}

    def activate(*args, **kwargs):
        assert kwargs["client"].token == "synthetic-verifier"
        effects["activated"].append(True)

    monkeypatch.setattr("pif_sdk.PIFClient", Client)
    monkeypatch.setattr(pif_sync, "bind_delivery", lambda *args, **kwargs: None)
    monkeypatch.setattr(pif_sync, "activate_delivery", activate)
    result = pif_sync._reconcile_pif_domain(registry, domain, original)
    assert result["processed"] == 1 and effects["activated"] == [True]
    assert effects["tokens"] == ["synthetic-runner", "synthetic-verifier"]
    assert original.pipeline_template == immutable_template


def test_missing_separate_verifier_fails_before_source_or_sql(monkeypatch):
    registry, domain, _ = scenario(monkeypatch)
    monkeypatch.delenv("TEST_VERIFIER")
    monkeypatch.setattr(pif_sync, "connection", lambda *a: pytest.fail("No SQL before identity preflight"))
    with pytest.raises(pif_sync.PIFUnavailable, match="verification identity"):
        pif_sync._reconcile_pif_domain(registry, domain, binding())
