from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from .config import Domain


class SourceUnavailable(RuntimeError):
    pass


def current_version(raw):
    """The native API orders versions newest first, including the original root."""
    if "versions" not in raw:
        return None
    versions = raw["versions"]
    if not isinstance(versions, list) or not versions:
        raise SourceUnavailable("Invalid source version metadata")
    identifiers = []
    for version in versions:
        if not isinstance(version, dict) or type(version.get("id")) is not int or version["id"] < 1:
            raise SourceUnavailable("Invalid source version metadata")
        identifiers.append(version["id"])
        checksum = version.get("checksum")
        if checksum is not None and (
            not isinstance(checksum, str) or not re.fullmatch(r"(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64})", checksum)
        ):
            raise SourceUnavailable("Invalid source version checksum")
    if len(set(identifiers)) != len(identifiers):
        raise SourceUnavailable("Duplicate source version identifiers")
    return versions[0]


def file_revision(metadata):
    """Only stable file identity fields; never PDF metadata, barcodes or language guesses."""
    result = {}
    for key in ("original_checksum", "archive_checksum"):
        if key not in metadata:
            continue
        value = metadata[key]
        if value is not None and (
            not isinstance(value, str) or not re.fullmatch(r"(?:[a-fA-F0-9]{32}|[a-fA-F0-9]{64})", value)
        ):
            raise SourceUnavailable("Invalid source file checksum")
        result[key] = value.lower() if value else value
    for key in ("original_size", "archive_size"):
        if key in metadata:
            value = metadata[key]
            if value is not None and (type(value) is not int or value < 0):
                raise SourceUnavailable("Invalid source file size")
            result[key] = value
    if "original_mime_type" in metadata:
        mime = metadata["original_mime_type"]
        if not isinstance(mime, str) or not 1 <= len(mime) <= 256:
            raise SourceUnavailable("Invalid source file type")
        result["original_mime_type"] = mime
    return result


@dataclass(frozen=True)
class Document:
    id: int
    title: str
    content: str
    tags: frozenset[str]
    owner: int | None
    modified: str
    raw: dict

    @property
    def fingerprint(self) -> str:
        # Fingerprint of the actual indexed text, not an invented original-file checksum.
        return hashlib.sha256(self.content.encode("utf-8")).hexdigest()

    @property
    def version_id(self) -> int | None:
        version = current_version(self.raw)
        return version["id"] if version else None

    @property
    def metadata_revision(self) -> str:
        current_version(self.raw)
        fields = {
            k: self.raw.get(k)
            for k in (
                "id",
                "title",
                "tags",
                "owner",
                "permissions",
                "modified",
                "custom_fields",
                "latest_version",
                "has_archive_version",
            )
        }
        for key in ("versions", "page_count"):
            if key in self.raw:
                fields[key] = self.raw[key]
        if self.raw.get("_file_revision"):
            fields["file_revision"] = self.raw["_file_revision"]
        return hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()


def eligible(document: Document, domain: Domain) -> bool:
    required = set(domain.route.require_all_tags) | {domain.route.approval_tag}
    forbidden = set(domain.route.deny_any_tags) | {"Rever/Indexacao"}
    if domain.sensitivity == "technical":
        forbidden.add("Sensivel/Restrito")
    elif not domain.allow_restricted or "Sensivel/Restrito" not in document.tags:
        return False
    return (
        required <= document.tags
        and not forbidden.intersection(document.tags)
        and document.owner in domain.route.approved_owner_ids
    )


class Paperless:
    """Only public REST API; per-principal tokens are never accepted from documents."""

    def __init__(self, base: str, token: str):
        parsed = urlparse(base)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
            raise ValueError("Invalid configured Paperless base")
        self.base = base.rstrip("/") + "/"
        self.client = httpx.Client(
            headers={"Authorization": f"Token {token}", "Accept": "application/json; version=10"},
            timeout=10,
            follow_redirects=False,
            trust_env=False,
        )

    def close(self):
        self.client.close()

    def request(self, method: str, path: str, **kwargs):
        # Absolute URLs from API pagination/webhooks are never followed with a token.
        if not path.startswith("api/") or ".." in path or "://" in path:
            raise ValueError("Only relative Paperless API paths are accepted")
        try:
            response = self.client.request(method, self.base + path, **kwargs)
            if response.status_code in {403, 404}:
                return None
            response.raise_for_status()
            if response.headers.get("X-Api-Version", "10") != "10":
                raise SourceUnavailable("Unsupported Paperless API version")
            if response.status_code == 204:
                return {}
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise SourceUnavailable("Paperless verification unavailable") from exc

    def objects(self, kind: str, max_pages: int = 1000) -> list[dict]:
        result = []
        for page in range(1, max_pages + 1):
            data = self.request("GET", f"api/{kind}/", params={"page": page, "page_size": 100})
            if data is None or "results" not in data:
                raise SourceUnavailable("Cannot enumerate visible objects")
            result.extend(data["results"])
            if not data.get("next"):
                return result
        raise SourceUnavailable("Pagination safety limit reached; nothing is reconciled")

    def tags(self) -> dict[int, str]:
        return {t["id"]: t["name"] for t in self.objects("tags")}

    def get_document(self, document_id: int, tags: dict[int, str] | None = None) -> Document | None:
        path = f"api/documents/{int(document_id)}/"
        data = self.request("GET", path, params={"full_perms": "true"})
        if data is None:
            return None
        if not isinstance(data, dict) or not isinstance(data.get("content"), str):
            raise SourceUnavailable("Missing extracted content")
        # Archive availability belongs to metadata/, not necessarily the detail
        # response. Use the same origin/token/ACL and a narrow identity allowlist.
        # A metadata denial/error/unknown field must not look like source absence
        # or a confirmed missing archive to the reconciler.
        metadata = self.request("GET", path + "metadata/")
        if not isinstance(metadata, dict) or type(metadata.get("has_archive_version")) is not bool:
            raise SourceUnavailable("Authenticated archive metadata unavailable")
        identity = file_revision(metadata)
        version = current_version(data)
        if (
            version
            and version.get("checksum")
            and identity.get("original_checksum")
            and version["checksum"].lower() != identity["original_checksum"]
        ):
            raise SourceUnavailable("Paperless version changed during verification")
        data = {
            **data,
            "has_archive_version": metadata["has_archive_version"],
            "_file_revision": identity,
        }
        names = tags if tags is not None else self.tags()
        return Document(
            id=data["id"],
            title=data["title"],
            content=data["content"],
            tags=frozenset(names[t] for t in data.get("tags", []) if t in names),
            owner=data.get("owner"),
            modified=data.get("modified", ""),
            raw=data,
        )
