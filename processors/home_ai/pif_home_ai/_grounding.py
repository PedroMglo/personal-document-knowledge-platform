"""Pure domain grounding policy, vendored unchanged in the approved PIF wheel."""

from __future__ import annotations

import hashlib
import json
import re
from uuid import NAMESPACE_URL, uuid5

TYPES = {
    kind: f"home.{kind}.v1" for kind in ("room", "material", "equipment", "energy", "maintenance", "relation")
}


class InvalidAIOutput(ValueError):
    """Sanitized: never includes source text or generated private content."""


def find_evidence(text: str, quote: str):
    """Recover an exact source span; only whitespace may have been normalized by the LLM."""
    start = text.find(quote)
    if start >= 0:
        return (start, start + len(quote))
    words = re.split("\\s+", quote.strip())
    if len(words) < 2:
        return None
    match = re.search("\\s+".join((re.escape(word) for word in words)), text)
    return match.span() if match else None


def ground_extraction(
    output: dict,
    *,
    text: str,
    physical_page: int,
    source_id: str,
    source_revision: str,
    paperless_id: int,
    run_id: str,
    model_revision: str,
):
    if physical_page < 1 or not source_id or (not source_revision) or (not run_id) or (not model_revision):
        raise InvalidAIOutput("Trusted source envelope missing")
    accepted, rejected = ([], [])
    seen = set()
    for ordinal, entity in enumerate(output["entities"]):
        if entity["evidence"]["page"] != physical_page:
            rejected.append({"ordinal": ordinal, "reason": "wrong_physical_page"})
            continue
        span = find_evidence(text, entity["evidence"]["quote"])
        if span is None:
            rejected.append({"ordinal": ordinal, "reason": "evidence_not_in_source"})
            continue
        quote = text[span[0] : span[1]]
        concrete = ("manufacturer", "model", "reference", "value", "unit", "room")
        if any((entity[k] is not None and find_evidence(quote, entity[k]) is None for k in concrete)):
            rejected.append({"ordinal": ordinal, "reason": "unsupported_field"})
            continue
        identity_body = {
            k: entity[k]
            for k in ("kind", "label", "room", "manufacturer", "model", "reference", "value", "status")
        }
        identity = json.dumps(identity_body, sort_keys=True, ensure_ascii=False)
        entity_id = str(uuid5(NAMESPACE_URL, f"pdkp:{source_id}:{physical_page}:{identity}"))
        if entity_id in seen:
            continue
        seen.add(entity_id)
        payload = {k: v for k, v in entity.items() if k != "evidence"}
        record = {
            "record_type": TYPES[entity["kind"]],
            "entity_id": entity_id,
            "source_id": source_id,
            "source_revision": source_revision,
            "source_hash": hashlib.sha256(text.encode()).hexdigest(),
            "paperless_document_id": paperless_id,
            "physical_page": physical_page,
            "evidence_quote": quote,
            "evidence_start": span[0],
            "evidence_end": span[1],
            "validation_state": "proposed",
            "documentary_status": entity["status"],
            "extraction_run_id": run_id,
            "model_revision": model_revision,
            "payload": payload,
        }
        accepted.append(record)
    return (accepted, rejected)
