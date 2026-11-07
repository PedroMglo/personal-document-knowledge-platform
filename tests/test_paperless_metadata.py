"""Synthetic HTTP transport checks; no live Paperless or private documents."""

import copy

import httpx
import pytest

from knowledge.config import Registry
from knowledge.paperless import Paperless, SourceUnavailable
from knowledge.pif_sync import missing_required_archive

DETAIL = {"id": 1, "title": "Synthetic", "content": "Texto sintético", "tags": [], "owner": 1, "modified": "fixed"}


def client(handler):
    reader = Paperless("http://127.0.0.1:18080", "synthetic-reader-token")
    reader.client.close()
    reader.client = httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=False, trust_env=False,
        headers={"Authorization": "Token synthetic-reader-token", "Accept": "application/json; version=10"})
    return reader


@pytest.mark.parametrize("archive", [True, False])
def test_archive_flag_comes_from_authenticated_metadata_not_detail(archive):
    calls = []

    def respond(request):
        assert request.headers["Authorization"] == "Token synthetic-reader-token"
        assert request.headers["Accept"] == "application/json; version=10"
        assert request.url.host == "127.0.0.1"
        calls.append(request.url.path)
        if request.url.path.endswith("metadata/"):
            return httpx.Response(200, json={"has_archive_version": archive, "unneeded_private_field": "not merged"})
        return httpx.Response(200, json={**DETAIL, "has_archive_version": not archive})

    reader = client(respond)
    try:
        doc = reader.get_document(1, {})
        assert doc.raw["has_archive_version"] is archive
        assert "unneeded_private_field" not in doc.raw
        domain = Registry.load("config/domains.ai.example.yaml").domain("home")
        assert missing_required_archive(domain, [doc]) == ([] if archive else [doc])
        assert calls == ["/api/documents/1/", "/api/documents/1/metadata/"]
    finally:
        reader.close()


@pytest.mark.parametrize("body", [{}, {"has_archive_version": None}, {"has_archive_version": "true"},
                                 {"has_archive_version": 1}, []])
def test_missing_or_malformed_metadata_never_becomes_absence_or_pending(body):
    reader = client(lambda r: httpx.Response(200, json=body if r.url.path.endswith("metadata/") else DETAIL))
    try:
        with pytest.raises(SourceUnavailable, match="archive metadata"):
            reader.get_document(1, {})
    finally:
        reader.close()


@pytest.mark.parametrize("failure", [403, 404, 503, 302, "timeout"])
def test_metadata_denial_or_transport_failure_never_revokes_source_or_follows_redirect(failure):
    calls = []

    def respond(request):
        calls.append(str(request.url))
        assert request.url.host == "127.0.0.1"
        if not request.url.path.endswith("metadata/"):
            return httpx.Response(200, json=DETAIL)
        if failure == "timeout":
            raise httpx.ReadTimeout("synthetic timeout")
        return httpx.Response(failure, headers={"Location": "https://external.invalid/metadata/"})

    reader = client(respond)
    try:
        with pytest.raises(SourceUnavailable):
            reader.get_document(1, {})
        assert len(calls) == 2
    finally:
        reader.close()


@pytest.mark.parametrize("status", [403, 404])
def test_detail_denied_returns_no_document_without_requesting_metadata(status):
    calls = []

    def respond(request):
        calls.append(request.url.path)
        return httpx.Response(status)

    reader = client(respond)
    try:
        assert reader.get_document(1, {}) is None
        assert calls == ["/api/documents/1/"]
    finally:
        reader.close()


def test_archive_transition_changes_revision_with_identical_detail_and_ocr():
    archive = False

    def respond(request):
        return httpx.Response(200, json={"has_archive_version": archive}
                              if request.url.path.endswith("metadata/") else copy.deepcopy(DETAIL))

    reader = client(respond)
    try:
        before = reader.get_document(1, {})
        archive = True
        after = reader.get_document(1, {})
        assert before.fingerprint == after.fingerprint
        assert before.metadata_revision != after.metadata_revision
    finally:
        reader.close()
