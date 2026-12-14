"""Paperless API v10 operations for the private Drive publisher."""

import hashlib
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit
from uuid import UUID

import requests

ARCHIVE_HASH = re.compile(r"[a-f0-9]{64}")
MAX_METADATA_BYTES = 2 * 1024 * 1024


class ArchiveError(RuntimeError):
    pass


def document_id(value):
    if type(value) is not int or value < 1:
        raise ArchiveError("Paperless provided an invalid document identity")
    return value


def task_id(value):
    try:
        if not isinstance(value, str) or str(UUID(value)) != value:
            raise ValueError()
    except ValueError:
        raise ArchiveError("Paperless provided an invalid task identity") from None
    return value


def ids(values):
    if not isinstance(values, (tuple, list)):
        raise ArchiveError("Paperless tags or grants are invalid")
    return {document_id(value) for value in values}


@dataclass(frozen=True)
class ArchivePolicy:
    publisher_user_id: int
    final_owner_id: int
    review_tags: tuple[int, ...]
    approval_tags: tuple[int, ...]

    def __post_init__(self):
        if document_id(self.publisher_user_id) == document_id(self.final_owner_id):
            raise ArchiveError("The archive owner and the publisher must be different users")
        review, approval = ids(self.review_tags), ids(self.approval_tags)
        if not review or not approval or review & approval:
            raise ArchiveError("The reviewed archive tags and indexing approvals must be disjoint")


class PaperlessArchive:
    def __init__(self, base: str, token: str, policy: ArchivePolicy, *, certificate_bundle=None):
        url = urlsplit(base)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.query or url.fragment or not token):
            raise ArchiveError("Invalid private Paperless configuration")
        self._base = base.rstrip("/")
        self.policy = policy
        self._certificate_bundle = certificate_bundle or True
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.headers.update({"Authorization": f"Token {token}", "Accept": "application/json; version=10"})

    def close(self):
        self._session.close()

    @property
    def policy_hash(self) -> str:
        binding = [self._base, self.policy.publisher_user_id, self.policy.final_owner_id,
                   sorted(ids(self.policy.review_tags)), sorted(ids(self.policy.approval_tags))]
        return hashlib.sha256(json.dumps(binding, separators=(",", ":")).encode()).hexdigest()

    @contextmanager
    def _response(self, method, path, **kwargs):
        try:
            with self._session.request(method, self._base + path, stream=True, allow_redirects=False,
                                       timeout=(10, 30), verify=self._certificate_bundle, **kwargs) as response:
                if response.status_code != 200 or response.headers.get("X-Api-Version") != "10":
                    raise ArchiveError("Unexpected Paperless API response")
                yield response
        except requests.RequestException:
            raise ArchiveError("Paperless response could not be verified") from None

    def _request(self, method, path, *, read_body=True, **kwargs):
        with self._response(method, path, **kwargs) as response:
            if not read_body:
                return None
            body = bytearray()
            for chunk in response.iter_content(chunk_size=64 * 1024):
                if len(body) + len(chunk) > MAX_METADATA_BYTES:
                    raise ArchiveError("Paperless metadata response exceeded the size limit")
                body.extend(chunk)
            try:
                return json.loads(body)
            except ValueError:
                raise ArchiveError("Paperless response could not be verified") from None

    @staticmethod
    def prefix(correlation: str) -> str:
        if not ARCHIVE_HASH.fullmatch(correlation):
            raise ArchiveError("Invalid archive correlation")
        return f"pdkp-{correlation}__"

    def submit(self, payload, correlation: str, root_id: int | None) -> str:
        filename = self.prefix(correlation) + "document" + payload.extension
        if root_id is None:
            path = "/api/documents/post_document/"
            data = {"title": payload.title[:127], "tags": sorted(ids(self.policy.review_tags))}
        else:
            path = f"/api/documents/{document_id(root_id)}/update_version/"
            data = {"version_label": correlation}
        return task_id(self._request("POST", path, data=data,
                                     files={"document": (filename, payload.stream, payload.mime_type)}))

    def find_task(self, correlation: str, known_task_id: str | None):
        prefix = self.prefix(correlation)
        params = {"owner": self.policy.publisher_user_id, "name": prefix, "page_size": 100}
        if known_task_id is not None:
            params["task_id"] = task_id(known_task_id)
        found = None
        observed = set()
        page_number = 1
        while True:
            page = self._request("GET", "/api/tasks/", params={**params, "page": page_number})
            if not isinstance(page, dict) or not isinstance(page.get("results"), list) or "next" not in page:
                raise ArchiveError("Paperless did not return paginated tasks")
            for candidate in page["results"]:
                if not isinstance(candidate, dict) or candidate.get("owner") != self.policy.publisher_user_id:
                    raise ArchiveError("Paperless task ownership could not be verified")
                candidate_id = task_id(candidate.get("task_id"))
                if candidate_id in observed or (known_task_id is not None and candidate_id != known_task_id):
                    raise ArchiveError("Paperless task identity could not be verified")
                observed.add(candidate_id)
                inputs = candidate.get("input_data")
                filename = inputs.get("filename") if isinstance(inputs, dict) else None
                matches = (candidate.get("task_type") == "consume_file" and isinstance(filename, str)
                           and filename.startswith(prefix))
                if matches:
                    if found is not None:
                        raise ArchiveError("Paperless returned multiple matching consumption tasks")
                    found = candidate
                elif known_task_id is not None:
                    raise ArchiveError("Paperless consumption task does not match the recorded intent")
            if page["next"] is None:
                return found
            if not isinstance(page["next"], str) or not page["results"]:
                raise ArchiveError("Paperless task listing is incomplete")
            page_number += 1

    def task_document(self, task: dict) -> tuple[int, int]:
        result = task.get("result_data")
        if task.get("status") != "success" or not isinstance(result, dict) or "duplicate_of" in result:
            raise ArchiveError("Paperless consumption needs review")
        version_id = document_id(result.get("document_id"))
        if task.get("related_document_ids") != [version_id]:
            raise ArchiveError("Paperless task does not identify this document version")
        mapping = self._request("GET", f"/api/documents/{version_id}/root/")
        if not isinstance(mapping, dict):
            raise ArchiveError("Paperless document root could not be verified")
        return document_id(mapping.get("root_id")), version_id

    def root(self, root_id: int) -> dict:
        doc = self._request("GET", f"/api/documents/{document_id(root_id)}/",
                            params={"fields": "id,owner,tags,permissions,versions", "full_perms": "true"})
        if not isinstance(doc, dict) or doc.get("id") != root_id or not isinstance(doc.get("versions"), list):
            raise ArchiveError("Paperless document root could not be verified")
        self.latest_version(doc)
        permissions = doc.get("permissions")
        if not isinstance(permissions, dict) or set(permissions) != {"view", "change"}:
            raise ArchiveError("Paperless document grants could not be verified")
        for grants in permissions.values():
            if not isinstance(grants, dict) or set(grants) != {"users", "groups"}:
                raise ArchiveError("Paperless document grants could not be verified")
            ids(grants["users"])
            ids(grants["groups"])
        return doc

    @staticmethod
    def latest_version(doc: dict) -> tuple[int, str]:
        versions = doc["versions"]
        if not versions or not isinstance(versions[0], dict):
            raise ArchiveError("Paperless current document version is missing")
        latest = versions[0]
        checksum = latest.get("checksum")
        if not isinstance(checksum, str) or not ARCHIVE_HASH.fullmatch(checksum):
            raise ArchiveError("Paperless current document checksum could not be verified")
        return document_id(latest.get("id")), checksum

    def correlated_update(self, doc: dict, correlation: str) -> int | None:
        matches = [version for version in doc["versions"] if isinstance(version, dict)
                   and version.get("version_label") == correlation]
        if not matches:
            return None
        version_id, _ = self.latest_version(doc)
        if len(matches) != 1 or matches[0] is not doc["versions"][0] or version_id == doc["id"]:
            raise ArchiveError("The correlated Paperless update is ambiguous or no longer current")
        return version_id

    def verify_private_root(self, doc: dict, *, final: bool, new_document: bool):
        owner = self.policy.final_owner_id if final else self.policy.publisher_user_id
        if doc.get("owner") != owner:
            raise ArchiveError("Paperless document owner does not match the reviewed policy")
        allowed = {self.policy.publisher_user_id}
        for grants in doc["permissions"].values():
            users = ids(grants["users"])
            if ids(grants["groups"]) or not users <= allowed or (final and users != allowed):
                raise ArchiveError("Paperless document is not private under the reviewed policy")
        if new_document:
            tags = ids(doc.get("tags"))
            if (not ids(self.policy.review_tags) <= tags or ids(self.policy.approval_tags) & tags
                    or len(doc["versions"]) != 1):
                raise ArchiveError("The new Paperless document is not awaiting private review")

    def transfer_to_owner(self, root_id: int):
        permissions = {action: {"users": [self.policy.publisher_user_id], "groups": []}
                       for action in ("view", "change")}
        self._request("PATCH", f"/api/documents/{document_id(root_id)}/", read_body=False,
                      json={"owner": self.policy.final_owner_id, "set_permissions": permissions})

    def verify_archive(self, root_id: int, version_id: int, sha256: str, *, correlation: str | None = None):
        metadata = self._request("GET", f"/api/documents/{document_id(root_id)}/metadata/",
                                 params={"version": document_id(version_id)})
        if (not isinstance(metadata, dict) or metadata.get("has_archive_version") is not True
                or metadata.get("original_checksum") != sha256):
            raise ArchiveError("Paperless did not provide the processed archive for this version and checksum")
        if correlation is not None:
            filename = metadata.get("original_filename")
            if not isinstance(filename, str) or not filename.startswith(self.prefix(correlation)):
                raise ArchiveError("The archived filename does not match the saved publication intent")

    def verify_original(self, root_id: int, version_id: int, sha256: str, byte_count: int):
        if type(byte_count) is not int or byte_count < 1:
            raise ArchiveError("The receipt lacks the original size")
        checksum = hashlib.sha256()
        size = 0
        path = f"/api/documents/{document_id(root_id)}/download/"
        with self._response("GET", path, params={"version": document_id(version_id), "original": "true"}) as response:
            for block in response.iter_content(chunk_size=64 * 1024):
                size += len(block)
                if size > byte_count:
                    raise ArchiveError("The Paperless original exceeded the receipt size")
                checksum.update(block)
        if size != byte_count or checksum.hexdigest() != sha256:
            raise ArchiveError("The Paperless original does not match the receipt")
