from __future__ import annotations

import hashlib
from typing import Literal
from uuid import uuid4

from pydantic import Field

from .config import Domain, Strict
from .paperless import Document


class IndexJob(Strict):
    contract: Literal["knowledge-index/v1"] = "knowledge-index/v1"
    event_id: str
    source_system: Literal["paperless-ngx"] = "paperless-ngx"
    paperless_document_id: int = Field(gt=0)
    content_fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    metadata_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    route_revision: int = Field(ge=1)
    target_domain: str = Field(pattern=r"^[a-z][a-z0-9_]{0,48}$")
    processing_profile: str
    idempotency_key: str
    correlation_id: str
    sensitivity: Literal["technical", "restricted"] = "technical"

    @classmethod
    def create(cls, doc: Document, domain: Domain, correlation_id: str):
        key = hashlib.sha256(
            f"{doc.id}:{doc.fingerprint}:{doc.metadata_revision}:"
            f"{domain.id}:{domain.route_revision}:{domain.processing_profile}:"
            f"{domain.embedding.model_dump_json()}".encode()
        ).hexdigest()
        return cls(
            event_id=str(uuid4()),
            paperless_document_id=doc.id,
            content_fingerprint=doc.fingerprint,
            metadata_revision=doc.metadata_revision,
            route_revision=domain.route_revision,
            target_domain=domain.id,
            processing_profile=domain.processing_profile,
            idempotency_key=key,
            correlation_id=correlation_id,
            sensitivity=domain.sensitivity,
        )


class PIFUnavailable(RuntimeError):
    pass


class PIFAdapter:
    """Dependency-injected published SDK transport; no invented PIF endpoints."""

    def __init__(self, submit=None):
        self.submit = submit

    def dispatch(self, job: IndexJob):
        if self.submit is None:
            raise PIFUnavailable("PIF execution transport is not published/configured")
        return self.submit(job.model_dump(mode="json"))
