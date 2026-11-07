from __future__ import annotations

import os
import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Route(Strict):
    require_all_tags: list[str] = Field(min_length=1)
    deny_any_tags: list[str] = Field(default_factory=lambda: ["Sensivel/Restrito", "Rever/Indexacao"])
    approved_owner_ids: list[int] = Field(min_length=1)
    approval_tag: str = "Indexacao/Aprovada"


class EmbeddingConfig(Strict):
    provider: str = "model2vec"
    model: str = "minishlab/potion-multilingual-128M"
    revision: str
    dimension: int = Field(default=256, ge=1, le=2000)
    path_env: str = "KNOWLEDGE_MODEL_PATH"
    endpoint_env: str = "KNOWLEDGE_OLLAMA_BASE"
    query_prefix: str = Field(default="", max_length=500)
    gpu_layers: int = Field(default=999, ge=1, le=1024)

    @model_validator(mode="after")
    def immutable_local_model(self):
        if self.provider == "model2vec":
            if not re.fullmatch(r"[a-f0-9]{40}", self.revision):
                raise ValueError("Pin Model2Vec model to immutable Hub commit")
        elif self.provider == "ollama":
            if not re.fullmatch(r"[a-f0-9]{64}", self.revision):
                raise ValueError("Pin local Ollama model to immutable digest")
        else:
            raise ValueError("Only installed local embedding providers are supported")
        return self


class LocalLLMConfig(Strict):
    provider: str = "ollama"
    model: str
    revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    endpoint_env: str = "KNOWLEDGE_OLLAMA_BASE"
    context: int = Field(default=8192, ge=4096, le=32768)
    max_output: int = Field(default=1600, ge=128, le=4096)
    gpu_layers: int = Field(default=999, ge=1, le=1024)

    @model_validator(mode="after")
    def local_only(self):
        if self.provider != "ollama":
            raise ValueError("Only installed local Ollama generation is supported")
        return self


class Domain(Strict):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,48}$")
    database: str = Field(pattern=r"^[a-z][a-z0-9_]{0,48}$")
    dsn_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]+$")
    migration_dsn_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]+$")
    adapter: str = "home"
    enabled: bool = True
    route_revision: int = Field(default=1, ge=1)
    processing_profile: str = "paperless-text-v1"
    sensitivity: str = "technical"
    allow_restricted: bool = False
    route: Route
    embedding: EmbeddingConfig
    answer_model: LocalLLMConfig | None = None

    @model_validator(mode="after")
    def reviewed_sensitivity_policy(self):
        if self.sensitivity == "technical":
            if self.allow_restricted:
                raise ValueError("Restricted opt-in requires a separate restricted domain")
        elif self.sensitivity == "restricted":
            if (
                not self.allow_restricted
                or "Sensivel/Restrito" not in self.route.require_all_tags
                or "Sensivel/Restrito" in self.route.deny_any_tags
                or not self.route.approval_tag.strip()
                or self.route.approval_tag == "Indexacao/Aprovada"
            ):
                raise ValueError(
                    "Restricted domains require explicit opt-in, restricted routing and a separate approval tag"
                )
        else:
            raise ValueError("Unknown domain sensitivity")
        return self

    def dsn(self, migrate: bool = False) -> str:
        from psycopg.conninfo import conninfo_to_dict

        value = os.environ[self.migration_dsn_env if migrate else self.dsn_env]
        if conninfo_to_dict(value).get("dbname") != self.database:
            raise ValueError("Domain DSN must address its explicitly configured database")
        return value


class Registry(Strict):
    version: int = 1
    default: str = "deny"
    control_dsn_env: str = "CONTROL_DATABASE_URL"
    control_database: str = "knowledge_control"
    paperless_api_env: str = "PAPERLESS_API_BASE"
    paperless_public_env: str = "PAPERLESS_PUBLIC_URL"
    sync_token_env: str = "PAPERLESS_SYNC_TOKEN"
    domains: list[Domain]

    @model_validator(mode="after")
    def valid(self):
        if self.version != 1 or self.default != "deny":
            raise ValueError("Only registry v1 with default deny is supported")
        if len({d.id for d in self.domains}) != len(self.domains):
            raise ValueError("Duplicate domain")
        if len({d.database for d in self.domains}) != len(self.domains):
            raise ValueError("Each domain requires an independent database")
        for d in self.domains:
            if d.processing_profile not in {
                "paperless-text-v1",
                "paperless-archive-pages-ai-v1",
                "paperless-original-pages-ai-v1",
                "paperless-single-page-ai-v1",
            }:
                raise ValueError("Unknown implemented document processing profile")
        return self

    @classmethod
    def load(cls, path: str | Path | None = None):
        return cls.model_validate(
            yaml.safe_load(
                Path(path or os.environ.get("KNOWLEDGE_CONFIG", "config/domains.local.yaml")).read_text()
            )
        )

    def domain(self, key: str) -> Domain:
        for domain in self.domains:
            if domain.id == key and domain.enabled:
                return domain
        raise KeyError(key)
