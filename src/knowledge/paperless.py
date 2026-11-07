from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from .config import Domain


class SourceUnavailable(RuntimeError):
    pass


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
    def metadata_revision(self) -> str:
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
        # response. Use the same origin/token/ACL and merge only this boolean.
        # A metadata denial/error/unknown field must not look like source absence
        # or a confirmed missing archive to the reconciler.
        metadata = self.request("GET", path + "metadata/")
        if not isinstance(metadata, dict) or type(metadata.get("has_archive_version")) is not bool:
            raise SourceUnavailable("Authenticated archive metadata unavailable")
        data = {**data, "has_archive_version": metadata["has_archive_version"]}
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
