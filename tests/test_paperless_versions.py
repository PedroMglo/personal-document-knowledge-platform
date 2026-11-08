"""Version identity, archive-only revisions and fail-closed snapshot checks."""

from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from knowledge.paperless import Document, Paperless, SourceUnavailable
from knowledge.query import QueryService


def document(raw):
    return Document(7, "Synthetic", "Unchanged OCR", frozenset(), 1, "fixed", raw)


def test_file_version_changes_revision_even_when_ocr_and_root_metadata_are_identical():
    before = document({"versions": [{"id": 7, "checksum": "a" * 64, "is_root": True}]})
    after = replace(before, raw={"versions": [
        {"id": 4, "checksum": "b" * 64, "is_root": False},
        {"id": 7, "checksum": "a" * 64, "is_root": True},
    ]})
    assert before.fingerprint == after.fingerprint
    assert before.metadata_revision != after.metadata_revision
    assert before.version_id == 7 and after.version_id == 4  # API order, not maximum ID.
    assert document({}).version_id is None  # Do not invent a version for a legacy response.


def test_changed_archive_checksum_invalidates_revision_without_new_ocr_or_version():
    before = document({"_file_revision": {"archive_checksum": "a" * 64}})
    after = replace(before, raw={"_file_revision": {"archive_checksum": "b" * 64}})
    assert before.fingerprint == after.fingerprint
    assert before.metadata_revision != after.metadata_revision


def test_source_reference_carries_only_the_live_verified_version():
    service = QueryService(None, None)
    domain = SimpleNamespace(id="synthetic", route_revision=1, sensitivity="technical")
    assert service.source_reference(domain, 7, "fingerprint", None)["paperless_version_id"] is None
    service.verified_versions[7] = 4
    reference = service.source_reference(domain, 7, "fingerprint", None)
    assert reference["paperless_document_id"] == 7 and reference["paperless_version_id"] == 4


@pytest.mark.parametrize("versions", [None, [], "latest", [{"id": True}], [{"id": 0}],
                                      [{"id": 1}, {"id": 1}], [{"id": 1, "checksum": "invalid"}]])
def test_malformed_version_metadata_never_becomes_unknown_or_absence(versions):
    with pytest.raises(SourceUnavailable):
        _ = document({"versions": versions}).metadata_revision


def test_revision_reader_refuses_detail_metadata_version_race_and_ignores_unneeded_fields():
    checksum = "a" * 64

    def respond(request):
        if request.url.path.endswith("metadata/"):
            return httpx.Response(200, json={
                "has_archive_version": True, "original_checksum": checksum,
                "archive_checksum": "c" * 64, "original_metadata": "not copied",
            })
        return httpx.Response(200, json={
            "id": 7, "title": "Synthetic", "content": "Unchanged OCR", "tags": [],
            "versions": [{"id": 7, "checksum": "a" * 64}],
        })

    reader = Paperless("http://127.0.0.1:1", "synthetic-token")
    reader.client.close()
    reader.client = httpx.Client(transport=httpx.MockTransport(respond))
    try:
        doc = reader.get_document(7, {})
        assert doc.version_id == 7 and "original_metadata" not in doc.raw
        assert doc.raw["_file_revision"]["archive_checksum"] == "c" * 64
        checksum = "b" * 64
        with pytest.raises(SourceUnavailable, match="changed during verification"):
            reader.get_document(7, {})
    finally:
        reader.close()
