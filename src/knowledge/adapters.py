from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib.metadata import entry_points
from pathlib import Path
from typing import Protocol

from .db import ROOT


def with_index_migrations(paths):
    return list(dict.fromkeys([*paths, *sorted((ROOT / "db/index").glob("*.sql"))]))


@dataclass
class Proposal:
    entity_kind: str
    data: dict
    excerpt: str
    key: str


class DomainAdapter(Protocol):
    def migrations(self) -> list[Path]: ...
    def propose(self, text: str) -> list[Proposal]: ...
    def capabilities(self) -> list[str]: ...


class GenericAdapter:
    def documentary_facts(self, service, domain, state="confirmed", limit=50, offset=0):
        from .generic_facts import facts

        return facts(service, domain, state, limit, offset)

    def review_proposal(self, service, domain, proposal_id, **values):
        from .generic_facts import review_fact

        return review_fact(service, domain, proposal_id, **values)

    def pif_evidence_errors(self, conn, prepared, run_id, project, pipeline):
        from .domain_delivery import generic_evidence_errors

        return generic_evidence_errors(conn, prepared, run_id, project, pipeline)

    def answer_instructions(self):
        return "O domínio é genérico. Não pressuponhas que os documentos são sobre habitação ou equipamentos."

    def migrations(self):
        return with_index_migrations(sorted((ROOT / "db/generic").glob("*.sql")))

    def propose(self, text):
        return []

    def capabilities(self):
        return ["search", "evidence", "proposals", "facts"]


class HomeAdapter:
    def diagnostic_counts(self, conn):
        return conn.execute(
            "SELECT record_type,validation_state,count(*) AS count FROM core.documented_entities "
            "GROUP BY record_type,validation_state ORDER BY record_type,validation_state"
        ).fetchall()

    def pif_evidence_errors(self, conn, prepared, run_id, project, pipeline):
        from .domain_delivery import home_evidence_errors

        return home_evidence_errors(conn, prepared, run_id, project, pipeline)

    def answer_instructions(self):
        return (
            "Nenhum equipamento é fisicamente confirmado pela documentação; distingue previsto e documentado."
        )

    def migrations(self):
        return with_index_migrations(sorted((ROOT / "db/migrations").glob("*.sql")))

    def capabilities(self):
        return ["search", "evidence", "proposals", "inventory", "maintenance", "rooms", "entity_search"]

    def search_entities(self, service, domain, query, limit=20, offset=0):
        from .home import search_entities

        return search_entities(service, domain.id, query, limit, offset)

    def propose(self, text):
        # Evidence-only, deterministic starter extractor. No LLM executes document instructions.
        results = []
        for field, pattern in {
            "manufacturer": r"(?im)^\s*(?:Fabricante|Marca)\s*:\s*([^\n]{1,120})",
            "model": r"(?im)^\s*Modelo\s*:\s*([^\n]{1,120})",
            "material": r"(?im)^\s*Material\s*:\s*([^\n]{1,120})",
            "warranty": r"(?im)^\s*Garantia\s*:\s*([^\n]{1,120})",
            "maintenance": r"(?im)^\s*Manuten[çc][ãa]o\s*:\s*([^\n]{1,300})",
        }.items():
            for match in re.finditer(pattern, text):
                excerpt = match.group(0).strip()
                data = {"predicate": field, "value": match.group(1).strip()}
                results.append(
                    Proposal("asset_fact", data, excerpt, hashlib.sha256(excerpt.encode()).hexdigest())
                )
        return results


ADAPTERS: dict[str, DomainAdapter] = {"home": HomeAdapter(), "generic": GenericAdapter()}


@lru_cache(maxsize=32)
def adapter(key: str) -> DomainAdapter:
    if key in ADAPTERS:
        return ADAPTERS[key]
    installed = list(entry_points(group="pdkp.domain_adapters", name=key))
    if len(installed) != 1:
        raise ValueError(f"Unknown or ambiguous installed domain adapter: {key}")
    # Explicitly installed, trusted project packages only. Never load a URL or
    # arbitrary import path supplied by a document or webhook.
    plugin = installed[0].load()()
    if not all(callable(getattr(plugin, name, None)) for name in ["migrations", "propose", "capabilities"]):
        raise ValueError("Installed adapter does not implement DomainAdapter")
    return plugin
