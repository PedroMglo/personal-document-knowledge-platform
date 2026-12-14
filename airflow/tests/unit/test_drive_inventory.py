import copy
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs

from dlt.extract.exceptions import ResourceExtractionError
from sources.pdkp_drive import (
    DRIVE_READONLY,
    FOLDER,
    SHORTCUT,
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
