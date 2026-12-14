import hashlib
import sys
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from uuid import NAMESPACE_URL, UUID, uuid5

from pdkp_knowledge.paperless_pages import ObservationChanged, ObservedDocument, PagePolicy, prepare_pages
from pdkp_paperless import SourceUnavailable, source_document, with_file_revision
from reportlab.pdfgen import canvas
from sources.pdkp_paperless_inventory import PaperlessReader, source_scope

SCAN_ID = UUID("f1326ba7-70d0-41f3-a23e-86043675e606")
SOURCE_ID = UUID("54703742-b766-42f3-a9b9-9dbb326aaa1e")
NAMES = {1: "Casa", 2: "Indexacao/Aprovada", 3: "Rever/Indexacao"}


class Download:
    status_code = 200
    headers = {"Content-Type": "application/pdf", "X-Api-Version": "10"}

    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def iter_content(self, *, chunk_size):
        midpoint = min(chunk_size, len(self.data) // 2)
        yield self.data[:midpoint]
        yield self.data[midpoint:]


class PagePreparationTest(unittest.TestCase):
    def setUp(self):
        stream = BytesIO()
        pdf = canvas.Canvas(stream)
        pdf.drawString(40, 750, "Synthetic evidence on the first page.")
        pdf.showPage()
        pdf.showPage()
        pdf.drawString(40, 750, "Synthetic evidence on the third page.")
        pdf.showPage()
        pdf.save()
        self.pdf = stream.getvalue()
        self.detail = {"id": 11, "title": "Synthetic", "content": "Synthetic OCR", "tags": [1, 2],
                       "owner": 7, "document_type": 4, "page_count": 3,
                       "versions": [{"id": 12, "checksum": "a" * 64}, {"id": 11, "checksum": "b" * 64}]}
        self.metadata = {"has_archive_version": True, "archive_size": len(self.pdf),
                         "archive_checksum": hashlib.md5(self.pdf, usedforsecurity=False).hexdigest(),
                         "original_mime_type": "application/pdf", "original_checksum": "a" * 64,
                         "original_size": len(self.pdf)}
        self.reader = PaperlessReader("http://paperless.example.invalid", "synthetic-token")
        self.addCleanup(self.reader.close)
        self.changed_after_download = False
        self.requests = []

    def fake_json(self, path, *, params=None, document_detail=False):
        self.requests.append((path, params))
        if path.endswith("/metadata/"):
            return self.metadata
        assert path == "/api/documents/11/" and document_detail
        if "fields" in params:
            return {key: self.detail[key] for key in params["fields"].split(",")}
        return self.detail

    def fake_download(self, url, *, params, stream, allow_redirects, timeout):
        self.requests.append((url, params))
        self.assertTrue(stream)
        self.assertFalse(allow_redirects)
        if self.changed_after_download:
            self.detail = {**self.detail, "tags": [1, 2, 3]}
        return Download(self.pdf)

    def prepare(self, *, profile="paperless-archive-pages-ai-v1", policy=None, transform=None,
                document_types=(4,), observed_policy=None):
        scope = source_scope(dict(domain_id="home", database="fixture", route_revision=2,
                                  processing_profile=profile, sensitivity="technical", allow_restricted=False,
                                  route=dict(require_all_tags=["Casa"], deny_any_tags=[], approved_owner_ids=[7],
                                             approval_tag="Indexacao/Aprovada",
                                             document_type_ids=None if document_types is None else list(document_types))))
        document = source_document(with_file_revision(self.detail, self.metadata), NAMES)
        row = ObservedDocument("home", SCAN_ID, document.id, document.version_id, document.fingerprint,
                               document.metadata_revision, observed_policy or scope.policy_hash, 2, profile, "ready")
        if transform:
            transform()
        with (
            TemporaryDirectory() as scratch,
            patch.object(self.reader, "tags", return_value=NAMES),
            patch.object(self.reader, "get", side_effect=self.fake_json),
            patch.object(self.reader._session, "get", side_effect=self.fake_download),
        ):
            return prepare_pages(self.reader, scope, row, source_uuid=SOURCE_ID, scratch=Path(scratch),
                                 pdf_python=Path(sys.executable), policy=policy or PagePolicy())

    def test_archive_version_preserves_blank_page_and_reviews_only_selected_page(self):
        result = self.prepare(policy=PagePolicy(extraction_pages=(3,)))
        self.assertEqual(result.page_count, 3)
        self.assertEqual(result.pdf_variant, "archive")
        self.assertEqual(result.pdf_sha256, hashlib.sha256(self.pdf).hexdigest())
        self.assertEqual([(row.physical_page, row.chunk_no, row.extract) for row in result.windows],
                         [(1, 1000, False), (3, 3000, True)])
        self.assertIn(("http://paperless.example.invalid/api/documents/11/download/",
                       {"original": "false", "version": 12}), self.requests)
        first = result.windows[0]
        self.assertEqual(first.id, uuid5(NAMESPACE_URL, f"pdkp:chunk:{SOURCE_ID}:1:0:{first.content_sha256}"))
        self.assertEqual(result.windows, self.prepare(policy=PagePolicy(extraction_pages=(3,))).windows)
        self.assertNotIn("Synthetic evidence", repr(result))
        self.assertNotIn("Synthetic evidence", repr(first))

    def test_original_pdf_is_selected_even_if_an_archive_exists(self):
        checksum = hashlib.sha256(self.pdf).hexdigest()
        self.metadata["original_checksum"] = checksum
        self.detail["versions"][0]["checksum"] = checksum
        result = self.prepare(profile="paperless-original-pages-ai-v1")
        self.assertEqual(result.pdf_variant, "original")
        self.assertIn(("http://paperless.example.invalid/api/documents/11/download/",
                       {"original": "true", "version": 12}), self.requests)

    def test_missing_archive_does_not_download_the_original(self):
        self.metadata["has_archive_version"] = False
        with self.assertRaisesRegex(SourceUnavailable, "archive is required"):
            self.prepare()
        self.assertFalse(any("download" in path for path, _ in self.requests))

    def test_corrupted_bytes_stale_route_and_revoked_permission_fail(self):
        known_pdf = self.pdf
        self.pdf = known_pdf[:40] + bytes([known_pdf[40] ^ 1]) + known_pdf[41:]
        with self.assertRaisesRegex(SourceUnavailable, "integrity"):
            self.prepare()
        self.pdf = known_pdf
        self.requests.clear()
        with self.assertRaises(ObservationChanged):
            self.prepare(transform=lambda: self.detail.update(modified="new-revision"))
        self.assertFalse(any("download" in path for path, _ in self.requests))
        self.changed_after_download = True
        with self.assertRaises(ObservationChanged):
            self.prepare()

    def test_unapproved_type_is_rejected_before_fetching_ocr(self):
        with self.assertRaises(ObservationChanged):
            self.prepare(document_types=(5,))
        self.assertEqual(self.requests, [("/api/documents/11/", {"fields": "id,tags,owner,document_type"})])

    def test_missing_type_allowlist_is_rejected_before_making_a_request(self):
        with self.assertRaisesRegex(ValueError, "document type allowlist"):
            self.prepare(document_types=None)
        self.assertEqual(self.requests, [])

    def test_same_revision_with_a_different_policy_is_refused_before_any_request(self):
        with self.assertRaises(ObservationChanged):
            self.prepare(observed_policy="0" * 64)
        self.assertEqual(self.requests, [])

    def test_single_page_ocr_requires_authenticated_page_count(self):
        with self.assertRaisesRegex(SourceUnavailable, "one verified"):
            self.prepare(profile="paperless-single-page-ai-v1")
        self.detail["page_count"] = 1
        result = self.prepare(profile="paperless-single-page-ai-v1", policy=PagePolicy(extraction_pages=()))
        self.assertIsNone(result.pdf_sha256)
        self.assertEqual([(row.physical_page, row.text, row.extract) for row in result.windows],
                         [(1, "Synthetic OCR", False)])
        self.assertFalse(any("download" in path for path, _ in self.requests))

    def test_parser_rejects_pdf_page_limit_and_invalid_page_selection(self):
        with self.assertRaisesRegex(SourceUnavailable, "PDF page extraction"):
            self.prepare(policy=PagePolicy(max_pdf_pages=2))
        with self.assertRaisesRegex(SourceUnavailable, "outside the verified revision"):
            self.prepare(policy=PagePolicy(extraction_pages=(4,)))
