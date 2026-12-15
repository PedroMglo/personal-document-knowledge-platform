"""Domain-scoped Paperless observations. Only revision metadata reaches dlt."""

import hashlib
import json
import re
from contextlib import closing
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from functools import cache
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from pdkp_paperless import (
    SourceUnavailable,
    eligible,
    route_allows,
    source_document,
    tag_names,
    validate_sensitivity,
    verify_detail,
    with_file_revision,
)

IDENTIFIER = re.compile(r"[a-z][a-z0-9_]{0,48}")
PROFILES = {
    "paperless-text-v1", "paperless-archive-pages-ai-v1", "paperless-original-pages-ai-v1",
    "paperless-single-page-ai-v1",
}
NULLABLE_FIELDS = {"paperless_version_id": "bigint", "content_fingerprint": "text", "metadata_revision": "text",
                   "has_archive_version": "bool"}
OBSERVATION_COLUMNS = {
    **{name: {"data_type": data_type, "nullable": False} for name, data_type in {
        "paperless_id": "bigint", "domain_id": "text", "route_revision": "bigint",
        "processing_profile": "text", "status": "text",
    }.items()},
    **{name: {"data_type": data_type, "nullable": True} for name, data_type in NULLABLE_FIELDS.items()},
}


def positive_id(value):
    if type(value) is not int or value < 1:
        raise SourceUnavailable("Paperless resource identity is invalid")
    return value


@dataclass(frozen=True)
class Route:
    require_all_tags: list[str]
    deny_any_tags: list[str]
    approved_owner_ids: list[int]
    approval_tag: str
    document_type_ids: list[int] | None = None

    def __post_init__(self):
        if (not isinstance(self.require_all_tags, list) or not self.require_all_tags
                or not isinstance(self.deny_any_tags, list) or not isinstance(self.approved_owner_ids, list)
                or not self.approved_owner_ids):
            raise ValueError("An explicit Paperless routing policy is required")
        if not all(isinstance(item, str) and item.strip() for item in
                   [*self.require_all_tags, *self.deny_any_tags, self.approval_tag]):
            raise ValueError("Paperless routing tags must be non-empty strings")
        for owner in self.approved_owner_ids:
            positive_id(owner)
        if self.document_type_ids is not None:
            if not isinstance(self.document_type_ids, list) or not self.document_type_ids:
                raise ValueError("A Paperless document type allowlist must be explicit and non-empty")
            for value in self.document_type_ids:
                positive_id(value)


@dataclass(frozen=True)
class SourceScope:
    domain_id: str
    database: str
    route_revision: int
    processing_profile: str
    sensitivity: str
    allow_restricted: bool
    route: Route

    def __post_init__(self):
        if (not IDENTIFIER.fullmatch(self.domain_id) or not IDENTIFIER.fullmatch(self.database)
                or type(self.route_revision) is not int or self.route_revision < 1
                or type(self.allow_restricted) is not bool or self.processing_profile not in PROFILES):
            raise ValueError("Invalid Paperless observation scope")
        validate_sensitivity(self.sensitivity, self.allow_restricted, self.route)

    @property
    def policy_hash(self) -> str:
        value = asdict(self)
        if self.route.document_type_ids is None:
            value["route"].pop("document_type_ids")
        return digest(value)


def source_scope(values: dict) -> SourceScope:
    return SourceScope(**{**values, "route": Route(**values["route"])})


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def inventory_digest(observed: dict[int, dict]) -> str:
    # Keep the canonical scalar order in dbt's paperless_scan_reconciles test.
    rows = ("|".join((str(key), entry["status"], str(entry["paperless_version_id"] or ""),
                      entry["content_fingerprint"], entry["metadata_revision"],
                      str(entry["has_archive_version"]).lower())) for key, entry in sorted(observed.items()))
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


class PaperlessReader:
    def __init__(self, base: str, token: str, *, certificate_bundle: str | None = None):
        url = urlsplit(base)
        if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
                or url.query or url.fragment or not token):
            raise ValueError("Invalid private Paperless location")
        self.base = base.rstrip("/")
        self._session = requests.Session()
        self._session.trust_env = False
        self._session.verify = certificate_bundle or True
        self._session.headers.update({"Authorization": f"Token {token}", "Accept": "application/json; version=10"})

    def close(self):
        self._session.close()

    def get(self, path, *, params=None, document_detail=False):
        try:
            response = self._session.get(self.base + path, params=params, timeout=(10, 30), allow_redirects=False)
            if document_detail and response.status_code in {403, 404}:
                return None
            if response.status_code != 200 or response.headers.get("X-Api-Version") != "10":
                raise SourceUnavailable("Paperless did not return the required API response")
            result = response.json()
        except (requests.RequestException, ValueError):
            raise SourceUnavailable("Paperless verification unavailable") from None
        if not isinstance(result, dict):
            raise SourceUnavailable("Paperless response has an invalid shape")
        return result

    def list_objects(self, path: str, fields: str):
        page_number = 1
        expected_count = None
        rows = {}
        while True:
            page = self.get(path, params={"fields": fields, "page": page_number, "page_size": 100, "ordering": "id"})
            count, results = page.get("count"), page.get("results")
            if (type(count) is not int or count < 0 or not isinstance(results, list) or "next" not in page
                    or (expected_count is not None and count != expected_count)):
                raise SourceUnavailable("Paperless pagination changed during observation")
            expected_count = count
            for entry in results:
                if not isinstance(entry, dict):
                    raise SourceUnavailable("Paperless pagination returned invalid objects")
                identifier = positive_id(entry.get("id"))
                if identifier in rows:
                    raise SourceUnavailable("Paperless pagination repeated an object")
                rows[identifier] = entry
            if len(rows) == count and page["next"] is None:
                return rows
            if len(rows) >= count or not isinstance(page["next"], str) or not results:
                raise SourceUnavailable("Paperless pagination is incomplete")
            page_number += 1

    def observe(self, scope: SourceScope, previous: set[int]):
        tags = self.tags()
        visible = self.list_objects("/api/documents/", "id")
        observed = {}
        # Also recheck previously observed IDs individually, even if a changing
        # paginated listing omits them. Only a scoped read can prove withdrawal.
        for document_id in sorted(set(visible) | previous):
            found = self.observe_document(scope, document_id, tags)
            if found is not None:
                observed[document_id] = found
        return observed

    def tags(self):
        names = {key: value.get("name") for key, value in self.list_objects("/api/tags/", "id,name").items()}
        if any(not isinstance(name, str) or not name for name in names.values()):
            raise SourceUnavailable("Paperless tag catalog is invalid")
        return names

    def authorized_document(self, scope: SourceScope, document_id: int, names: dict[int, str]):
        path = f"/api/documents/{positive_id(document_id)}/"
        document_types = scope.route.document_type_ids
        fields = "id,tags,owner" if document_types is None else "id,tags,owner,document_type"
        policy_fields = self.get(path, params={"fields": fields}, document_detail=True)
        if policy_fields is None:
            return None
        if positive_id(policy_fields.get("id")) != document_id:
            raise SourceUnavailable("Paperless routing metadata refers to another document")
        tags = self._classified_tags(policy_fields, names)
        if not route_allows(tags, policy_fields.get("owner"), scope) or not self._classified_type(
            policy_fields, document_types
        ):
            return None
        detail = self.get(path, params={"full_perms": "true"}, document_detail=True)
        if detail is None:
            return None
        verify_detail(detail, document_id)
        self._classified_tags(detail, names)
        metadata = self.get(path + "metadata/")
        document = source_document(with_file_revision(detail, metadata), names)
        if not eligible(document, scope) or not self._classified_type(document.raw, document_types):
            return None
        return document

    def observe_document(self, scope: SourceScope, document_id: int, names: dict[int, str]):
        document = self.authorized_document(scope, document_id, names)
        if document is None:
            return None
        archive = document.raw["has_archive_version"]
        profile = scope.processing_profile
        if profile == "paperless-archive-pages-ai-v1" and not archive:
            status = "awaiting_archive"
        elif profile == "paperless-text-v1" and not document.content.strip():
            status = "awaiting_ocr"
        elif profile != "paperless-text-v1" and document.version_id is None:
            status = "awaiting_version"
        else:
            status = "ready"
        return {"status": status, "paperless_version_id": document.version_id,
                "content_fingerprint": document.fingerprint, "metadata_revision": document.metadata_revision,
                "has_archive_version": archive}

    def download_pdf(self, document, *, variant: str, max_bytes: int, output):
        """Stream only the verified root and exact revision into a private file."""
        metadata = document.raw["_file_revision"]
        if variant == "archive":
            if document.raw["has_archive_version"] is not True:
                raise SourceUnavailable("Paperless archive is required")
        elif variant != "original" or metadata.get("original_mime_type") != "application/pdf":
            raise SourceUnavailable("Paperless original PDF is required")
        checksum, size = metadata.get(f"{variant}_checksum"), metadata.get(f"{variant}_size")
        if not checksum or type(size) is not int or not 1 <= size <= max_bytes:
            raise SourceUnavailable("Paperless PDF checksum or size is outside the reviewed bounds")
        path = f"/api/documents/{positive_id(document.id)}/download/"
        params = {"version": positive_id(document.version_id), "original": str(variant == "original").lower()}
        sha256 = hashlib.sha256()
        source_hash = hashlib.md5(usedforsecurity=False) if len(checksum) == 32 else sha256
        received = 0
        try:
            with self._session.get(self.base + path, params=params, timeout=(10, 30),
                                   stream=True, allow_redirects=False) as response:
                if (response.status_code != 200 or response.headers.get("X-Api-Version") != "10"
                        or response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/pdf"):
                    raise SourceUnavailable("Paperless did not return the authorized PDF revision")
                for block in response.iter_content(chunk_size=64 * 1024):
                    received += len(block)
                    if received > size:
                        raise SourceUnavailable("Paperless PDF exceeded its declared size")
                    output.write(block)
                    sha256.update(block)
                    if source_hash is not sha256:
                        source_hash.update(block)
        except requests.RequestException:
            raise SourceUnavailable("Paperless PDF download unavailable") from None
        if received != size or checksum != source_hash.hexdigest():
            raise SourceUnavailable("Paperless PDF integrity could not be verified")
        output.seek(0)
        return sha256.hexdigest()

    @staticmethod
    def _classified_type(detail, document_types):
        value = detail.get("document_type")
        return document_types is None or (type(value) is int and value in document_types)

    @staticmethod
    def _classified_tags(data, names):
        if not isinstance(data.get("tags"), list):
            raise SourceUnavailable("Paperless routing classification is missing")
        visible = tag_names(data, names)
        if set(data["tags"]) - names.keys():
            raise SourceUnavailable("Paperless document references unverified tags")
        return visible


def paperless_inventory(scope: SourceScope, reader_factory, source_binding: str, registered_ids=(), *,
                        webhook_cutoff: datetime | None = None):
    import dlt

    registered = {positive_id(identifier) for identifier in registered_ids}

    @dlt.source(name="paperless_inventory")
    def requested_scope():
        @cache
        def capture():
            state = dlt.current.source_state()
            if state.get("source_binding", source_binding) != source_binding:
                raise SourceUnavailable("Existing Paperless checkpoint belongs to a different source scope")
            previous_revision = state.get("route_revision", 0)
            if (previous_revision > scope.route_revision or (previous_revision == scope.route_revision
                    and state.get("policy_hash") != scope.policy_hash)):
                raise SourceUnavailable("Paperless routing policy changed without a newer revision")
            previous = state.get("observed", {})
            previously_observed = {int(key) for key in previous}
            with closing(reader_factory()) as reader:
                observed = reader.observe(scope, previously_observed | registered)
            current = {str(key): value for key, value in observed.items()}
            entries = {"domain_id": scope.domain_id, "route_revision": scope.route_revision,
                       "processing_profile": scope.processing_profile}
            changes = [dict(entries, paperless_id=key, **record) for key, record in observed.items()
                       if previous_revision != scope.route_revision or previous.get(str(key)) != record]
            # A source may predate the dlt checkpoint or exist only in the
            # catalogue after an interrupted publication. Recheck both scopes.
            absent_registered = registered - observed.keys()
            confirmed = set(state.get("absent_registered", [])) if previous_revision == scope.route_revision else set()
            for key in sorted((previously_observed - observed.keys()) | (absent_registered - confirmed)):
                changes.append(dict(entries, paperless_id=key, status="revoked", **dict.fromkeys(NULLABLE_FIELDS)))
            receipt = dict(entries, scan_id=str(uuid4()), observed_at=datetime.now(UTC),
                           policy_sha256=scope.policy_hash, inventory_sha256=inventory_digest(observed),
                           visible_approved=len(current), changes=len(changes))
            if webhook_cutoff is not None:
                receipt["webhook_cutoff"] = webhook_cutoff
            state.update(source_binding=source_binding, route_revision=scope.route_revision,
                         policy_hash=scope.policy_hash, observed=current, absent_registered=sorted(absent_registered))
            return changes, receipt, previous_revision == 0

        @dlt.resource(name="paperless_sources", primary_key="paperless_id", write_disposition="merge",
                      columns=OBSERVATION_COLUMNS)
        def sources():
            changes, _, first_scan = capture()
            if first_scan and not changes:
                yield dlt.mark.materialize_table_schema()
            else:
                yield from changes

        @dlt.resource(name="paperless_scans", write_disposition="append")
        def scans():
            _, receipt, _ = capture()
            yield receipt

        return sources, scans

    return requested_scope()
