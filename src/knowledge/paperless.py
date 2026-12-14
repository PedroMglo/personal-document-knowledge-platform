from __future__ import annotations

from urllib.parse import urlparse

import httpx
from pdkp_paperless import (
    Document,
    SourceUnavailable,
    current_version,
    eligible,
    file_revision,
    source_document,
    verify_detail,
    with_file_revision,
)

__all__ = ["Document", "Paperless", "SourceUnavailable", "current_version", "eligible", "file_revision"]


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
        verify_detail(data, int(document_id))
        metadata = self.request("GET", path + "metadata/")
        data = with_file_revision(data, metadata)
        names = tags if tags is not None else self.tags()
        return source_document(data, names)
