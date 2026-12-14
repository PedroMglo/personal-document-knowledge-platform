"""Paperless document identity and routing shared by the API and Airflow."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass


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
        for key in ("versions", "page_count", "document_type"):
            if key in self.raw:
                fields[key] = self.raw[key]
        if self.raw.get("_file_revision"):
            fields["file_revision"] = self.raw["_file_revision"]
        return hashlib.sha256(json.dumps(fields, sort_keys=True, default=str).encode()).hexdigest()


def eligible(document: Document, domain) -> bool:
    type_ids = getattr(domain.route, "document_type_ids", None)
    document_type = document.raw.get("document_type")
    return route_allows(document.tags, document.owner, domain) and (
        type_ids is None or (type(document_type) is int and document_type in type_ids)
    )


def route_allows(tags: frozenset[str], owner: int | None, domain) -> bool:
    required = set(domain.route.require_all_tags) | {domain.route.approval_tag}
    forbidden = set(domain.route.deny_any_tags) | {"Rever/Indexacao"}
    if domain.sensitivity == "technical":
        forbidden.add("Sensivel/Restrito")
    elif not domain.allow_restricted or "Sensivel/Restrito" not in tags:
        return False
    return (required <= tags and not forbidden.intersection(tags)
            and type(owner) is int and owner in domain.route.approved_owner_ids)


def validate_sensitivity(sensitivity, allow_restricted, route):
    if sensitivity == "technical":
        if allow_restricted:
            raise ValueError("Restricted opt-in requires a separate restricted domain")
    elif sensitivity == "restricted":
        if (not allow_restricted or "Sensivel/Restrito" not in route.require_all_tags
                or "Sensivel/Restrito" in route.deny_any_tags or not route.approval_tag.strip()
                or route.approval_tag == "Indexacao/Aprovada"):
            raise ValueError("Restricted domains require explicit opt-in, restricted routing and a separate approval tag")
    else:
        raise ValueError("Unknown domain sensitivity")


def verify_detail(data, expected_id: int):
    if (not isinstance(data, dict) or type(data.get("id")) is not int or data["id"] != expected_id
            or not isinstance(data.get("title"), str) or not isinstance(data.get("content"), str)):
        raise SourceUnavailable("Paperless document identity or extracted content unavailable")


def with_file_revision(data: dict, metadata) -> dict:
    if not isinstance(metadata, dict) or type(metadata.get("has_archive_version")) is not bool:
        raise SourceUnavailable("Authenticated archive metadata unavailable")
    identity = file_revision(metadata)
    version = current_version(data)
    if (version and version.get("checksum") and identity.get("original_checksum")
            and version["checksum"].lower() != identity["original_checksum"]):
        raise SourceUnavailable("Paperless version changed during verification")
    return {**data, "has_archive_version": metadata["has_archive_version"], "_file_revision": identity}


def tag_names(data: dict, names: dict[int, str]) -> frozenset[str]:
    identifiers = data.get("tags", [])
    if not isinstance(identifiers, list) or any(type(tag) is not int or tag < 1 for tag in identifiers):
        raise SourceUnavailable("Paperless document tags unavailable")
    return frozenset(names[tag] for tag in identifiers if tag in names)


def source_document(data: dict, names: dict[int, str]) -> Document:
    return Document(
        id=data["id"], title=data["title"], content=data["content"], tags=tag_names(data, names),
        owner=data.get("owner"), modified=data.get("modified", ""), raw=data,
    )
