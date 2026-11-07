"""Domain-neutral documentary claims. PIF owns all I/O, inference and routing."""

import hashlib
import json
import re
from uuid import NAMESPACE_URL, uuid5

from pif_sdk.processors import ProcessResult


def revision(value):
    digest = value.removeprefix("sha256:")
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("immutable_model_revision_required")
    return digest


def span(text, quote):
    start = text.find(quote)
    if start >= 0:
        return start, start + len(quote)
    words = re.split(r"\s+", quote.strip())
    if len(words) < 2:
        return None
    match = re.search(r"\s+".join(re.escape(word) for word in words), text)
    return match.span() if match else None


def chunk(row):
    return {
        "record_type": "document.chunk.v1",
        "id": row["chunk_id"],
        "source_id": row["source_id"],
        "source_revision": row["source_revision"],
        "document_source_id": row["document_source_id"],
        "document_fingerprint": row["document_fingerprint"],
        "chunk_no": row["chunk_no"],
        "page_no": row["physical_page"],
        "content": row["content"],
        "content_hash": hashlib.sha256(row["content"].encode()).hexdigest(),
    }


class Prepare:
    def process(self, batch, context):
        records = []
        for source in batch.records:
            document_id = int(source["id"])
            if getattr(context, "batch_scope", "dataset") == "source" and str(document_id) != context.source_id:
                raise ValueError("source_context_document_mismatch")
            ref = context.arguments["source_refs"].get(str(document_id))
            if ref is None:
                raise ValueError("source_not_in_approved_domain_envelope")
            if context.arguments.get("single_page_only"):
                if source.get("page_count") != 1:
                    raise ValueError("single_page_source_required")
                page = 1
            else:
                page = source["physical_page"]
            if type(page) is not int or page < 1:
                raise ValueError("verified_physical_page_required")
            text = source["content"]
            size = context.arguments.get("chunk_size", 4000)
            for offset in range(0, len(text), size):
                part = text[offset : offset + size]
                if not part.strip():
                    continue
                digest = hashlib.sha256(part.encode()).hexdigest()
                row = {
                    "record_type": "document.window.v1",
                    "source_id": source["source_id"],
                    "source_revision": source["source_revision"],
                    "document_source_id": ref["source_uuid"],
                    "document_fingerprint": ref["content_fingerprint"],
                    "paperless_document_id": document_id,
                    "physical_page": page,
                    "content": part,
                    "chunk_no": page * 1000 + offset // size,
                    "chunk_id": str(
                        uuid5(NAMESPACE_URL, f"pdkp:generic:{ref['source_uuid']}:{page}:{offset}:{digest}")
                    ),
                }
                selected = context.arguments.get("extraction_page_numbers")
                records.append(row if selected is None or page in selected else chunk(row))
        return ProcessResult(
            records=records, metrics={"input_rows": len(batch.records), "output_rows": len(records)}
        )


class Extract:
    def process(self, batch, context):
        mediated = context.structured_outputs
        expected = {i for i, row in enumerate(batch.records) if row["record_type"] == "document.window.v1"}
        if mediated is None or len(mediated.items) != len(expected):
            raise ValueError("authorized_structured_outputs_required")
        items = {item.record_index: item for item in mediated.items}
        if set(items) != expected:
            raise ValueError("structured_batch_alignment_invalid")
        records = []
        rejected = accepted = 0
        seen = set()
        for index, row in enumerate(batch.records):
            if row["record_type"] == "document.chunk.v1":
                records.append(row)
                continue
            item = items[index]
            digest = hashlib.sha256(row["content"].encode()).hexdigest()
            if (
                item.input_sha256 != digest
                or item.source_id != row["source_id"]
                or item.source_revision != row["source_revision"]
            ):
                raise ValueError("structured_provenance_mismatch")
            for claim in item.output["claims"]:
                quote = claim["evidence"]["quote"]
                found = span(row["content"], quote)
                if (
                    claim["evidence"]["page"] != row["physical_page"]
                    or found is None
                    or any(
                        claim[field] is not None
                        and span(row["content"][found[0] : found[1]], claim[field]) is None
                        for field in ["subject", "value"]
                    )
                ):
                    rejected += 1
                    continue
                payload = {key: claim[key] for key in ["subject", "predicate", "value", "documentary_status"]}
                key = hashlib.sha256(
                    json.dumps(
                        [row["document_source_id"], row["physical_page"], payload],
                        ensure_ascii=False,
                        sort_keys=True,
                    ).encode()
                ).hexdigest()
                if key in seen:
                    continue
                seen.add(key)
                accepted += 1
                records.append(
                    {
                        "record_type": "document.fact.v1",
                        "id": str(uuid5(NAMESPACE_URL, "pdkp:fact:" + key)),
                        "source_id": row["source_id"],
                        "source_revision": row["source_revision"],
                        "document_source_id": row["document_source_id"],
                        "document_fingerprint": row["document_fingerprint"],
                        "entity_kind": "documentary_fact",
                        "proposed_data": payload,
                        "proposal_key": key,
                        "source_fingerprint": row["document_fingerprint"],
                        "provenance_available": True,
                        "state": "proposed",
                        "evidence": {
                            "paperless_document_id": row["paperless_document_id"],
                            "page": row["physical_page"],
                            "excerpt": row["content"][found[0] : found[1]],
                            "source_hash": digest,
                            "pif_run_id": context.run_id,
                            "model_revision": revision(mediated.model_revision),
                        },
                    }
                )
            records.append(chunk(row))
        return ProcessResult(
            records=records,
            metrics={
                "input_rows": len(batch.records),
                "output_rows": len(records),
                "accepted_records": accepted,
                "rejected_records": rejected,
                "pending_records": accepted,
            },
        )


class Embeddings:
    def process(self, batch, context):
        embedded = context.embedding
        expected = [i for i, row in enumerate(batch.records) if row["record_type"] == "document.chunk.v1"]
        if embedded is None or embedded.record_indexes != expected or len(embedded.vectors) != len(expected):
            raise ValueError("authorized_embedding_alignment_required")
        records = []
        vectors = dict(zip(expected, embedded.vectors, strict=True))
        for index, row in enumerate(batch.records):
            records.append(row)
            if index in vectors:
                records.append(
                    {
                        "record_type": "document.embedding.v1",
                        "source_id": row["source_id"],
                        "source_revision": row["source_revision"],
                        "document_source_id": row["document_source_id"],
                        "document_fingerprint": row["document_fingerprint"],
                        "chunk_id": row["id"],
                        "model_key": f"ollama:{embedded.model_id}@{revision(embedded.model_revision)}:{embedded.dimensions}",
                        "embedding": vectors[index],
                    }
                )
        return ProcessResult(
            records=records, metrics={"input_rows": len(batch.records), "output_rows": len(records)}
        )
