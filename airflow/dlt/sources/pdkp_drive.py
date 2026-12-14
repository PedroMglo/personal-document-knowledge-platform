"""Bounded Drive inventory and the dlt resource that tracks observed revisions."""

import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPException
from tempfile import TemporaryFile
from typing import BinaryIO
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, proxy_bypass
from zipfile import BadZipFile, ZipFile

FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
DRIVE_READONLY = "https://www.googleapis.com/auth/drive.readonly"
OAUTH_HOST = "oauth2.googleapis.com"
DRIVE_HOST = "www.googleapis.com"
GOOGLE_ID = re.compile(r"[A-Za-z0-9_-]+")
SHA256 = re.compile(r"[A-Fa-f0-9]{64}")
FILE_FIELDS = "id,mimeType,parents,trashed,version,sha256Checksum,capabilities(canDownload)"
PDF = "application/pdf"
JPEG = "image/jpeg"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
EXPORT_TYPES = {
    "application/vnd.google-apps.document": (PDF, "google-docs-pdf-v1"),
    "application/vnd.google-apps.spreadsheet": (XLSX, "google-sheets-xlsx-v1"),
}
FILE_EXTENSIONS = {PDF: ".pdf", JPEG: ".jpg", XLSX: ".xlsx"}


class DriveInventoryError(RuntimeError):
    pass


class UnsupportedDocument(DriveInventoryError):
    pass


@dataclass(frozen=True)
class DrivePayload:
    stream: BinaryIO
    title: str
    mime_type: str
    extension: str
    sha256: str
    size: int
    export_policy: str = "original"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify_workspace_export(stream: BinaryIO, mime_type: str):
    if mime_type == PDF and stream.read(5) != b"%PDF-":
        raise DriveInventoryError("Drive returned a non-PDF Workspace export")
    if mime_type == XLSX:
        try:
            with ZipFile(stream) as book:
                for member in ("[Content_Types].xml", "xl/workbook.xml"):
                    book.getinfo(member)
        except (BadZipFile, KeyError):
            raise DriveInventoryError("Drive returned a non-XLSX Workspace export") from None


class DriveAPI:
    """Use an owner-approved OAuth refresh credential supplied at task runtime."""

    def __init__(self, client_id: str, client_secret: str, refresh_token: str, *, proxies=None):
        if not all((client_id, client_secret, refresh_token)):
            raise DriveInventoryError("Missing Drive OAuth credentials")
        if proxies is None:
            self._opener = oauth_opener = build_opener(ProxyHandler({}), NoRedirect())
        else:
            if (
                not isinstance(proxies, dict) or proxies.keys() != {"oauth", "api"}
                or any(not isinstance(url, str) or not re.fullmatch(r"http://[a-z][a-z0-9-]{1,62}:\d{4,5}", url)
                       or not 1024 <= int(url.rsplit(":", 1)[1]) <= 65535 for url in proxies.values())
                or any(proxy_bypass(host) for host in (OAUTH_HOST, DRIVE_HOST))
                or proxies["oauth"] == proxies["api"]
            ):
                raise DriveInventoryError("Google HTTPS proxy bindings are invalid")
            oauth_opener = build_opener(ProxyHandler({"https": proxies["oauth"]}), NoRedirect())
            self._opener = build_opener(ProxyHandler({"https": proxies["api"]}), NoRedirect())
        form = urlencode({
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        })
        token = self._request(Request(f"https://{OAUTH_HOST}/token", data=form.encode()), opener=oauth_opener)
        scope = token.get("scope")
        access_token = token.get("access_token")
        token_type = token.get("token_type")
        if (not isinstance(scope, str) or set(scope.split()) != {DRIVE_READONLY}
                or not isinstance(token_type, str) or token_type.lower() != "bearer"
                or not isinstance(access_token, str) or not access_token):
            raise DriveInventoryError("Drive OAuth did not return a scoped read-only bearer token")
        self._access_token = access_token

    def _request(self, request: Request, *, opener=None) -> dict:
        try:
            with (self._opener if opener is None else opener).open(request, timeout=20) as response:
                body = json.load(response)
        except (URLError, OSError, HTTPException, ValueError):
            raise DriveInventoryError("Google API request failed") from None
        if not isinstance(body, dict):
            raise DriveInventoryError("Google API response is not an object")
        return body

    def _drive_request(self, path: str, params: dict) -> Request:
        return Request(
            f"https://{DRIVE_HOST}/drive/v3/{path}?{urlencode(params)}",
            headers={"Authorization": f"Bearer {self._access_token}"},
        )

    def get(self, path: str, params: dict) -> dict:
        return self._request(self._drive_request(path, params))

    def folders(self, root_id: str) -> frozenset[str]:
        return folder_snapshot(self.get, root_id)[1]

    def _revision(self, root_id: str, file_id: str, version: str, folders: frozenset[str]) -> dict:
        item = self.get(f"files/{file_id}", {
            "fields": FILE_FIELDS + ",name,size", "supportsAllDrives": "true",
        })
        if item.get("id") != file_id or item.get("trashed") is not False:
            raise DriveInventoryError("Drive document identity is unavailable")
        metadata = file_observation(item)
        if metadata["drive_version"] != version or metadata["download_allowed"] is not True:
            raise DriveInventoryError("Drive revision or download permission changed")
        seen = {file_id}
        current = item
        while True:
            parents = current.get("parents")
            if not isinstance(parents, list) or len(parents) != 1:
                raise DriveInventoryError("Document is outside the configured Drive tree")
            parent_id = google_id(parents[0])
            if parent_id not in folders:
                raise DriveInventoryError("Document is outside the configured Drive tree")
            if parent_id in seen:
                raise DriveInventoryError("Drive returned a cyclic folder tree")
            seen.add(parent_id)
            current = self.get(f"files/{parent_id}", {
                "fields": "id,mimeType,trashed,parents", "supportsAllDrives": "true",
            })
            if (current.get("id") != parent_id or current.get("mimeType") != FOLDER
                    or current.get("trashed") is not False):
                raise DriveInventoryError("The Drive parent folder is unavailable")
            if parent_id == root_id:
                return item

    @contextmanager
    def download(self, root_id: str, file_id: str, version: str, *, folders, staging_dir, max_bytes: int):
        """Stage an authorized revision and verify it again before exposing the bytes."""
        root_id, file_id = google_id(root_id), google_id(file_id)
        if root_id == file_id or type(max_bytes) is not int or max_bytes < 1:
            raise DriveInventoryError("Invalid Drive staging configuration")
        revision = self._revision(root_id, file_id, version, folders)
        native_type = revision["mimeType"]
        export = EXPORT_TYPES.get(native_type)
        if export is None and native_type not in {PDF, JPEG}:
            raise UnsupportedDocument("Drive format requires review")
        mime_type, export_policy = export or (native_type, "original")
        if export:
            request = self._drive_request(f"files/{file_id}/export", {"mimeType": mime_type})
        else:
            request = self._drive_request(f"files/{file_id}", {"alt": "media", "supportsAllDrives": "true"})
        title = revision.get("name")
        if not isinstance(title, str) or not title.strip():
            raise DriveInventoryError("Drive returned an invalid document name")
        digest = hashlib.sha256()
        size = 0
        with TemporaryFile(dir=staging_dir) as staged:
            try:
                with self._opener.open(request, timeout=30) as response:
                    while chunk := response.read(64 * 1024):
                        size += len(chunk)
                        if size > max_bytes:
                            raise DriveInventoryError("Drive payload exceeds the configured archive size")
                        digest.update(chunk)
                        staged.write(chunk)
            except (URLError, OSError, HTTPException):
                raise DriveInventoryError("Drive download or export failed") from None
            data_hash = digest.hexdigest()
            if not size or (not export and revision.get("size") != str(size)):
                raise DriveInventoryError("Drive payload could not be verified against its size")
            expected_hash = revision.get("sha256Checksum")
            if not export and expected_hash and data_hash != expected_hash.lower():
                raise DriveInventoryError("Drive payload checksum mismatch")
            if self._revision(root_id, file_id, version, folders) != revision:
                raise DriveInventoryError("Drive document changed during transfer")
            if export:
                staged.seek(0)
                verify_workspace_export(staged, mime_type)
            staged.seek(0)
            yield DrivePayload(staged, title, mime_type, FILE_EXTENSIONS[mime_type], data_hash, size, export_policy)


def google_id(value: object) -> str:
    if not isinstance(value, str) or not GOOGLE_ID.fullmatch(value) or value == "root":
        raise DriveInventoryError("Invalid Drive resource identifier")
    return value


def children(get, folder_id: str, drive_id: str | None):
    params = {
        "q": f"'{folder_id}' in parents and trashed = false",
        "fields": f"nextPageToken,incompleteSearch,files({FILE_FIELDS})",
        "pageSize": 100,
        "spaces": "drive",
        "supportsAllDrives": "true",
        "includeItemsFromAllDrives": "true",
        "corpora": "drive" if drive_id else "user",
    }
    if drive_id:
        params["driveId"] = drive_id
    visited_tokens = set()
    while True:
        page = get("files", params)
        items = page.get("files")
        if page.get("incompleteSearch", False) is not False or not isinstance(items, list):
            raise DriveInventoryError("Incomplete Drive listing")
        yield from items
        token = page.get("nextPageToken")
        if token is None:
            return
        if not isinstance(token, str) or not token or token in visited_tokens:
            raise DriveInventoryError("Invalid Drive pagination token")
        visited_tokens.add(token)
        params["pageToken"] = token


def folder_snapshot(get, folder_id: str) -> tuple[dict[str, dict], frozenset[str]]:
    """Read only the configured tree. Complete every page before producing output."""
    folder_id = google_id(folder_id)
    root = get(f"files/{folder_id}", {
        "fields": "id,mimeType,trashed,driveId",
        "supportsAllDrives": "true",
    })
    if root.get("id") != folder_id or root.get("mimeType") != FOLDER or root.get("trashed") is not False:
        raise DriveInventoryError("Configured Drive folder is unavailable")
    drive_id = google_id(root["driveId"]) if "driveId" in root else None
    pending = [folder_id]
    seen = {folder_id}
    folders = {folder_id}
    files = {}
    while pending:
        parent = pending.pop()
        for item in children(get, parent, drive_id):
            if not isinstance(item, dict) or item.get("parents") != [parent] or item.get("trashed") is not False:
                raise DriveInventoryError("Drive returned a child outside the requested folder")
            file_id = google_id(item.get("id"))
            if file_id in seen:
                raise DriveInventoryError("Drive inventory returned a resource twice")
            seen.add(file_id)
            mime_type = item.get("mimeType")
            if mime_type == FOLDER:
                pending.append(file_id)
                folders.add(file_id)
            elif mime_type != SHORTCUT:
                files[file_id] = file_observation(item)
    return files, frozenset(folders)


def observe_folder(get, folder_id: str) -> dict[str, dict]:
    return folder_snapshot(get, folder_id)[0]


def file_observation(item: dict) -> dict:
    version = item.get("version")
    mime_type = item.get("mimeType")
    checksum = item.get("sha256Checksum")
    capabilities = item.get("capabilities", {})
    if (not isinstance(version, str) or not re.fullmatch(r"[1-9][0-9]{0,19}", version)
            or not isinstance(mime_type, str) or not mime_type
            or (checksum is not None and (not isinstance(checksum, str) or not SHA256.fullmatch(checksum)))
            or not isinstance(capabilities, dict)
            or ("canDownload" in capabilities and type(capabilities["canDownload"]) is not bool)):
        raise DriveInventoryError("Drive returned invalid file revision metadata")
    return {
        "drive_version": version,
        "mime_type": mime_type,
        "source_sha256": checksum.lower() if checksum else None,
        "download_allowed": capabilities.get("canDownload"),
    }


def drive_inventory(get, folder_id: str):
    import dlt

    @dlt.resource(
        name="drive_inventory",
        primary_key="file_id",
        write_disposition="merge",
        columns={
            "source_sha256": {"data_type": "text"},
            "download_allowed": {"data_type": "bool"},
        },
    )
    def inventory():
        state = dlt.current.resource_state()
        if state.get("folder_id", folder_id) != folder_id:
            raise DriveInventoryError("The Drive inventory is bound to another folder")
        previous = state.get("files", {})
        observed = observe_folder(get, folder_id)
        for file_id, metadata in observed.items():
            if previous.get(file_id) != metadata:
                yield {"file_id": file_id, "visibility": "observed", **metadata}
        for file_id in sorted(previous.keys() - observed.keys()):
            # A listing is not a deletion or a verified ACL revocation.
            yield {"file_id": file_id, "visibility": "unobserved", **previous[file_id]}
        state.update(folder_id=folder_id, files=observed)

    return inventory
