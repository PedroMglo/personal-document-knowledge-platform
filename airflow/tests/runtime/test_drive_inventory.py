import copy
import hashlib
import json
import unittest
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.parse import parse_qs
from zipfile import ZipFile

from dlt.extract.exceptions import ResourceExtractionError
from sources.pdkp_drive import (
    DRIVE_READONLY,
    FOLDER,
    PDF,
    SHORTCUT,
    XLSX,
    DriveAPI,
    DriveInventoryError,
    drive_inventory,
    observe_folder,
)

ROOT = "approved-folder"


def item(file_id, parent=ROOT, mime_type="application/pdf", **overrides):
    return {"id": file_id, "parents": [parent], "mimeType": mime_type, "trashed": False,
            "version": "12", **overrides}


class DriveFixture:
    def __init__(self):
        self.root = {"id": ROOT, "mimeType": FOLDER, "trashed": False}
        self.pages = {(ROOT, None): {"files": [item("file-a")]}}
        self.requests = []

    def get(self, path, params):
        self.requests.append((path, dict(params)))
        if path == f"files/{ROOT}":
            return self.root
        if path != "files":
            raise AssertionError(f"Unexpected method: {path}")
        folder_id, remaining = params["q"].removeprefix("'").split("'", maxsplit=1)
        if remaining != " in parents and trashed = false":
            raise AssertionError("Unexpected predicate")
        return self.pages[(folder_id, params.get("pageToken"))]


class DriveInventoryTest(unittest.TestCase):
    def test_paginates_and_visits_only_real_child_folders(self):
        drive = DriveFixture()
        drive.root["driveId"] = "shared-drive"
        drive.pages = {
            (ROOT, None): {"files": [item("folder-a", mime_type=FOLDER)], "nextPageToken": "second"},
            (ROOT, "second"): {"files": [item("shortcut-a", mime_type=SHORTCUT), item("file-a")]},
            ("folder-a", None): {"files": [item("file-b", "folder-a", capabilities={"canDownload": False})]},
        }
        observed = observe_folder(drive.get, ROOT)
        self.assertEqual(set(observed), {"file-a", "file-b"})
        self.assertIs(observed["file-b"]["download_allowed"], False)
        self.assertEqual(len(drive.requests), 4)
        for _, params in drive.requests[1:]:
            self.assertEqual((params["corpora"], params["driveId"]), ("drive", "shared-drive"))
            self.assertNotIn("name", params["fields"])

    def test_incremental_delta_and_reappearance_through_the_dlt_resource(self):
        drive = DriveFixture()
        state = {}
        with patch("dlt.current.resource_state", return_value=state):
            first = list(drive_inventory(drive.get, ROOT))
            self.assertEqual([(r["file_id"], r["visibility"]) for r in first], [("file-a", "observed")])
            self.assertEqual(list(drive_inventory(drive.get, ROOT)), [])

            drive.pages[(ROOT, None)]["files"] = [item("file-a", version="13", sha256Checksum="A" * 64)]
            updated, = list(drive_inventory(drive.get, ROOT))
            self.assertEqual((updated["drive_version"], updated["source_sha256"]), ("13", "a" * 64))

            drive.pages[(ROOT, None)]["files"] = []
            missing, = list(drive_inventory(drive.get, ROOT))
            self.assertEqual((missing["visibility"], missing["drive_version"]), ("unobserved", "13"))
            self.assertEqual(list(drive_inventory(drive.get, ROOT)), [])

            drive.pages[(ROOT, None)]["files"] = [item("file-a", version="13", sha256Checksum="A" * 64)]
            returned, = list(drive_inventory(drive.get, ROOT))
            self.assertEqual(returned, updated)

    def test_failed_or_out_of_scope_result_does_not_advance_the_checkpoint(self):
        drive = DriveFixture()
        state = {"folder_id": ROOT, "files": {"previous-file": {"drive_version": "10"}}}
        previous = copy.deepcopy(state)
        drive.pages[(ROOT, None)]["nextPageToken"] = "second"
        cases = (
            {"files": [], "incompleteSearch": True},
            {"files": [item("other-file", "outside-root")]},
            {"files": [], "nextPageToken": "second"},
            {"files": [item("file-a")]},
            {"files": [item("invalid-version", version=None)]},
        )
        with patch("dlt.current.resource_state", return_value=state):
            for page in cases:
                with self.subTest(page=page):
                    drive.pages[(ROOT, "second")] = page
                    with self.assertRaises(ResourceExtractionError) as failed:
                        next(iter(drive_inventory(drive.get, ROOT)))
                    self.assertIsInstance(failed.exception.__cause__, DriveInventoryError)
                    self.assertEqual(state, previous)

    def test_refuses_alias_or_checkpoint_reassigned_to_a_different_folder(self):
        drive = DriveFixture()
        with self.assertRaises(DriveInventoryError):
            observe_folder(drive.get, "root")
        with patch("dlt.current.resource_state", return_value={"folder_id": "different-folder"}):
            with self.assertRaises(ResourceExtractionError) as failed:
                list(drive_inventory(drive.get, ROOT))
            self.assertIsInstance(failed.exception.__cause__, DriveInventoryError)
        self.assertEqual(drive.requests, [])

    def test_oauth_only_requests_the_fixed_endpoints_and_rejects_broader_tokens(self):
        token = {"token_type": "Bearer", "access_token": "fixture", "scope": DRIVE_READONLY}
        with patch.object(DriveAPI, "_request", side_effect=[token, {"files": []}]) as request:
            api = DriveAPI("fixture-id", "fixture-secret", "fixture-refresh")
            api.get("files", {"q": "approved"})
        (exchange,), (metadata,) = [call.args for call in request.call_args_list]
        self.assertEqual(exchange.full_url, "https://oauth2.googleapis.com/token")
        self.assertEqual(parse_qs(exchange.data.decode())["grant_type"], ["refresh_token"])
        self.assertEqual(metadata.full_url, "https://www.googleapis.com/drive/v3/files?q=approved")
        self.assertEqual(metadata.get_header("Authorization"), "Bearer fixture")
        token["scope"] += " https://www.googleapis.com/auth/drive"
        with patch.object(DriveAPI, "_request", return_value=token):
            with self.assertRaises(DriveInventoryError):
                DriveAPI("fixture-id", "fixture-secret", "fixture-refresh")

    def test_oauth_and_content_use_distinct_reviewed_proxy_listeners(self):
        proxies = {"oauth": "http://proxy-fixture:31281", "api": "http://proxy-fixture:31282"}
        token = {"token_type": "Bearer", "access_token": "fixture", "scope": DRIVE_READONLY}
        oauth, content = Mock(), Mock()
        oauth.open.return_value = BytesIO(json.dumps(token).encode())
        content.open.return_value = BytesIO(b'{"files":[]}')
        with (patch("sources.pdkp_drive.proxy_bypass", return_value=False),
              patch("sources.pdkp_drive.build_opener", side_effect=[oauth, content]) as build):
            api = DriveAPI("fixture-id", "fixture-secret", "fixture-refresh", proxies=proxies)
            self.assertEqual(api.get("files", {}), {"files": []})
        self.assertEqual([call.args[0].proxies for call in build.call_args_list],
                         [{"https": proxies["oauth"]}, {"https": proxies["api"]}])
        self.assertEqual(oauth.open.call_args.args[0].host, "oauth2.googleapis.com")
        self.assertEqual(content.open.call_args.args[0].host, "www.googleapis.com")
        self.assertEqual(content.open.call_args.args[0].get_header("Authorization"), "Bearer fixture")
        with (patch("sources.pdkp_drive.proxy_bypass", return_value=True),
              patch("sources.pdkp_drive.build_opener") as build):
            with self.assertRaisesRegex(DriveInventoryError, "proxy bindings"):
                DriveAPI("fixture-id", "fixture-secret", "fixture-refresh", proxies=proxies)
        build.assert_not_called()

    def test_download_checks_scoped_ancestry_and_version_before_and_after(self):
        content = b"%PDF-1.7 fixture"
        checksum = hashlib.sha256(content).hexdigest()
        file = item("file-a", parent="child-folder", name="fixture.pdf", size=str(len(content)),
                    capabilities={"canDownload": True}, sha256Checksum=checksum)
        child = item("child-folder", mime_type=FOLDER)
        root = {"id": ROOT, "mimeType": FOLDER, "trashed": False}
        with patch.object(DriveAPI, "_request", return_value={"token_type": "Bearer", "access_token": "fixture",
                                                             "scope": DRIVE_READONLY}):
            api = DriveAPI("fixture-id", "fixture-secret", "fixture-refresh")
        api.get = Mock(side_effect=[file, child, root, file, child, root])
        api._opener = Mock()
        api._opener.open.return_value = BytesIO(content)
        with TemporaryDirectory() as working_dir:
            options = {"folders": {ROOT, "child-folder"}, "staging_dir": working_dir, "max_bytes": 100}
            with api.download(ROOT, "file-a", "12", **options) as payload:
                self.assertEqual((payload.stream.read(), payload.sha256, payload.mime_type), (content, checksum, PDF))
            self.assertEqual(len(api.get.call_args_list), 6)
            self.assertEqual(api._opener.open.call_args.args[0].full_url,
                             "https://www.googleapis.com/drive/v3/files/file-a?alt=media&supportsAllDrives=true")

            api.get.reset_mock(side_effect=True)
            api.get.side_effect = [dict(file, parents=["out-of-scope"])]
            api._opener.reset_mock()
            with self.assertRaisesRegex(DriveInventoryError, "outside the configured Drive tree"):
                with api.download(ROOT, "file-a", "12", **options):
                    self.fail("An out-of-scope file cannot be staged")
            api._opener.open.assert_not_called()
            self.assertEqual(api.get.call_count, 1)

            api.get.side_effect = [file, child, root, dict(file, version="13")]
            api._opener.open.return_value = BytesIO(content)
            with self.assertRaisesRegex(DriveInventoryError, "revision or download permission changed"):
                with api.download(ROOT, "file-a", "12", **options):
                    self.fail("A file that changed during transfer cannot be published")

    def test_workspace_exports_preserve_bytes_type_and_policy(self):
        book = BytesIO()
        with ZipFile(book, "w") as package:
            package.writestr("[Content_Types].xml", "<Types/>")
            package.writestr("xl/workbook.xml", "<workbook/>")
        cases = (
            ("application/vnd.google-apps.document", PDF, ".pdf", "google-docs-pdf-v1", b"%PDF-1.7 fixture"),
            ("application/vnd.google-apps.spreadsheet", XLSX, ".xlsx", "google-sheets-xlsx-v1", book.getvalue()),
        )
        with patch.object(DriveAPI, "_request", return_value={"token_type": "Bearer", "access_token": "fixture",
                                                             "scope": DRIVE_READONLY}):
            api = DriveAPI("fixture-id", "fixture-secret", "fixture-refresh")
        root = {"id": ROOT, "mimeType": FOLDER, "trashed": False}
        with TemporaryDirectory() as working_dir:
            for source, mime, extension, policy, content in cases:
                with self.subTest(source=source):
                    file = item("file-a", mime_type=source, name="synthetic", capabilities={"canDownload": True})
                    api.get = Mock(side_effect=[file, root, file, root])
                    api._opener = Mock()
                    api._opener.open.return_value = BytesIO(content)
                    options = {"folders": {ROOT}, "staging_dir": working_dir, "max_bytes": 2048}
                    with api.download(ROOT, "file-a", "12", **options) as payload:
                        self.assertEqual((payload.mime_type, payload.extension, payload.export_policy),
                                         (mime, extension, policy))
                        self.assertEqual((payload.stream.read(), payload.sha256),
                                         (content, hashlib.sha256(content).hexdigest()))
                    request = api._opener.open.call_args.args[0]
                    self.assertTrue(request.full_url.split("?")[0].endswith("/files/file-a/export"))
                    self.assertEqual(parse_qs(request.full_url.split("?")[1]), {"mimeType": [mime]})

                    api.get = Mock(side_effect=[file, root, file, root])
                    api._opener.open.return_value = BytesIO(b'{"error":"incorrect response body"}')
                    with self.assertRaisesRegex(DriveInventoryError, "Workspace export"):
                        with api.download(ROOT, "file-a", "12", **options):
                            self.fail("A response with the wrong format cannot reach the archive publisher")
