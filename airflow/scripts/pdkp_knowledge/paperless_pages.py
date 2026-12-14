"""Prepare private page windows from one eligible, unchanged Paperless revision."""

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryFile
from uuid import NAMESPACE_URL, UUID, uuid5

from pdkp_paperless import Document, SourceUnavailable
from sources.pdkp_paperless_inventory import PaperlessReader, SourceScope, digest

from .pdf_text import MAX_RESULT_BYTES, MAX_TEXT_BYTES, PARSER_VERSION

PDF_VARIANTS = {"paperless-archive-pages-ai-v1": "archive", "paperless-original-pages-ai-v1": "original"}
SINGLE_PAGE = "paperless-single-page-ai-v1"
CHECKSUM = re.compile(r"[a-f0-9]{64}")


class ObservationChanged(SourceUnavailable):
    """Keep earlier index evidence and await a fresh scoped observation."""


class ScanSuperseded(ObservationChanged):
    """A different complete scan is current for the same approved policy."""


@dataclass(frozen=True)
class ObservedDocument:
    domain_id: str
    scan_id: UUID
    paperless_id: int
    paperless_version_id: int
    content_fingerprint: str
    metadata_revision: str
    policy_sha256: str
    route_revision: int
    processing_profile: str
    status: str

    def __post_init__(self):
        if (
            not isinstance(self.scan_id, UUID)
            or any(type(value) is not int or value < 1 for value in (
                self.paperless_id, self.paperless_version_id, self.route_revision,
            ))
            or not all(isinstance(value, str) and CHECKSUM.fullmatch(value) for value in (
                self.content_fingerprint, self.metadata_revision, self.policy_sha256,
            ))
            or self.status != "ready" or self.processing_profile not in (*PDF_VARIANTS, SINGLE_PAGE)
        ):
            raise ValueError("Page preparation requires a complete, ready observation")

    def verify(self, document: Document | None) -> Document:
        if document is None or (
            document.id, document.version_id, document.fingerprint, document.metadata_revision
        ) != (self.paperless_id, self.paperless_version_id, self.content_fingerprint, self.metadata_revision):
            raise ObservationChanged("Paperless eligibility or revision changed after the observation")
        return document


@dataclass(frozen=True)
class PagePolicy:
    extraction_pages: tuple[int, ...] | None = None
    chunk_size: int = 1600
    max_pdf_bytes: int = 64 * 1024 * 1024
    max_pdf_pages: int = 512
    pdf_memory_mib: int = 512
    pdf_timeout_seconds: int = 60

    def __post_init__(self):
        for value, minimum, maximum in (
            (self.chunk_size, 800, 6000), (self.max_pdf_bytes, 1024, 256 * 1024 * 1024),
            (self.max_pdf_pages, 1, 10000), (self.pdf_memory_mib, 128, 2048), (self.pdf_timeout_seconds, 1, 300),
        ):
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError("Paperless page policy is outside the reviewed bounds")
        if self.extraction_pages is not None and any(
            type(value) is not int or not 1 <= value <= self.max_pdf_pages for value in self.extraction_pages
        ):
            raise ValueError("Page selection must use positive physical page numbers")


@dataclass(frozen=True)
class PageWindow:
    id: UUID
    physical_page: int
    chunk_no: int
    offset: int
    text: str = field(repr=False)
    content_sha256: str
    page_revision: str
    extract: bool


@dataclass(frozen=True)
class PreparedPages:
    source: ObservedDocument
    source_uuid: UUID
    pdf_variant: str | None
    pdf_sha256: str | None
    page_count: int
    windows: tuple[PageWindow, ...] = field(repr=False)


def parse_pdf(pdf, *, python: Path, scratch: Path, policy: PagePolicy) -> list[str]:
    if not python.is_absolute() or not python.is_file():
        raise ValueError("Approved PDF parser runtime is unavailable")
    script = Path(__file__).with_name("pdf_text.py").absolute()
    with TemporaryFile(dir=scratch) as output:
        try:
            subprocess.run(
                [python, "-I", "-B", "-X", "utf8", script, str(policy.max_pdf_pages),
                 str(policy.pdf_memory_mib), str(policy.pdf_timeout_seconds)],
                stdin=pdf, stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=policy.pdf_timeout_seconds,
                cwd=scratch, env={"PATH": os.defpath, "LANG": "C.UTF-8"},
            )
            output.seek(0)
            raw = output.read(MAX_RESULT_BYTES + 1)
            if len(raw) > MAX_RESULT_BYTES:
                raise ValueError()
            pages = json.loads(raw)
            if not isinstance(pages, list) or not 1 <= len(pages) <= policy.max_pdf_pages or not all(
                isinstance(page, str) for page in pages
            ):
                raise ValueError()
        except (ValueError, OSError, subprocess.SubprocessError):
            raise SourceUnavailable("PDF page extraction could not be verified") from None
    return pages


def prepare_pages(
    reader: PaperlessReader, scope: SourceScope, observation: ObservedDocument, *,
    source_uuid: UUID, policy: PagePolicy, scratch: Path, pdf_python: Path,
) -> PreparedPages:
    if (observation.domain_id, observation.route_revision, observation.processing_profile, observation.policy_sha256) != (
        scope.domain_id, scope.route_revision, scope.processing_profile, scope.policy_hash
    ) or not isinstance(source_uuid, UUID):
        raise ObservationChanged("Page preparation requires the observed domain and route revision")
    if scope.route.document_type_ids is None:
        raise ValueError("Page preparation needs a reviewed Paperless document type allowlist")
    document = observation.verify(reader.authorized_document(scope, observation.paperless_id, reader.tags()))
    variant = PDF_VARIANTS.get(observation.processing_profile)
    pdf_sha256 = None
    if variant:
        with TemporaryFile(dir=scratch) as pdf:
            pdf_sha256 = reader.download_pdf(document, variant=variant, max_bytes=policy.max_pdf_bytes, output=pdf)
            pages = parse_pdf(pdf, python=pdf_python, scratch=scratch, policy=policy)
    else:
        if type(document.raw.get("page_count")) is not int or document.raw["page_count"] != 1:
            raise SourceUnavailable("Single-page OCR requires one verified physical page")
        pages = [document.content]
    observation.verify(reader.authorized_document(scope, observation.paperless_id, reader.tags()))
    if sum(len(page.encode()) for page in pages) > MAX_TEXT_BYTES or not any(page.strip() for page in pages):
        raise SourceUnavailable("Paperless has no usable page text within the reviewed bounds")
    if policy.extraction_pages and max(policy.extraction_pages) > len(pages):
        raise SourceUnavailable("Page selection refers to a page outside the verified revision")
    windows = page_windows(pages, observation, source_uuid, policy, variant, pdf_sha256)
    return PreparedPages(observation, source_uuid, variant, pdf_sha256, len(pages), windows)


def page_windows(pages, observation, source_uuid, policy, variant, pdf_sha256):
    size = policy.chunk_size
    stride = max(1000, max((len(text) + size - 1) // size for text in pages))
    windows = []
    namespace = "chunk" if observation.domain_id == "home" else "generic"
    selected = None if policy.extraction_pages is None else set(policy.extraction_pages)
    for page, page_text in enumerate(pages, 1):
        revision = digest([
            observation.domain_id, observation.paperless_id, observation.paperless_version_id,
            observation.content_fingerprint, observation.metadata_revision, observation.policy_sha256,
            variant, pdf_sha256, PARSER_VERSION if variant else None, page,
            hashlib.sha256(page_text.encode()).hexdigest(),
        ])
        for offset in range(0, len(page_text), size):
            text = page_text[offset:offset + size]
            if text.strip():
                checksum = hashlib.sha256(text.encode()).hexdigest()
                chunk_id = uuid5(NAMESPACE_URL, f"pdkp:{namespace}:{source_uuid}:{page}:{offset}:{checksum}")
                windows.append(PageWindow(
                    chunk_id, page, page * stride + offset // size, offset, text, checksum, revision,
                    selected is None or page in selected,
                ))
    return tuple(windows)
