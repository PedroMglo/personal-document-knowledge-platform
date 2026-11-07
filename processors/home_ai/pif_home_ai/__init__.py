"""Domain processors. Inference and routing are exclusively mediated by PIF."""

import hashlib
import re
from uuid import NAMESPACE_URL, uuid5

from pif_sdk.processors import ProcessResult

from ._grounding import ground_extraction


def canonical_revision(value):
    digest = value.removeprefix("sha256:")
    if not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("immutable_local_model_digest_required")
    return digest


def chunk_record(row):
    return {
        "record_type": "home.chunk.v1",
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


class PreparePages:
    def process(self, batch, context):
        args = context.arguments
        refs = args["source_refs"]
        records = []
        for row in batch.records:
            document_id = int(row[args.get("document_field", "id")])
            if getattr(context, "batch_scope", "dataset") == "source" and str(document_id) != context.source_id:
                raise ValueError("source_context_document_mismatch")
            reference = refs.get(str(document_id))
            if reference is None:
                raise ValueError("source_not_in_approved_domain_envelope")
            if args.get("single_page_only"):
                if row.get("page_count") != 1:
                    raise ValueError("single_page_source_required")
                physical_page = 1
            else:
                physical_page = row[args.get("page_field", "physical_page")]
            if type(physical_page) is not int or physical_page < 1:
                raise ValueError("verified_physical_page_required")
            if args.get("page_numbers") and physical_page not in args["page_numbers"]:
                continue
            text = row[args.get("field", "content")]
            if not isinstance(text, str):
                raise ValueError("page_text_required")
            size = args.get("chunk_size", 4000)
            for offset in range(0, len(text), size):
                part = text[offset : offset + size]
                if not part.strip():
                    continue
                chunk_id = str(
                    uuid5(
                        NAMESPACE_URL,
                        f"pdkp:chunk:{reference['source_uuid']}:{physical_page}:{offset}:{hashlib.sha256(part.encode()).hexdigest()}",
                    )
                )
                records.append(
                    {
                        "record_type": "home.page.v1",
                        "source_id": row["source_id"],
                        "document_source_id": reference["source_uuid"],
                        "source_revision": row["source_revision"],
                        "document_fingerprint": reference["content_fingerprint"],
                        "metadata_revision": reference["metadata_revision"],
                        "paperless_document_id": document_id,
                        "physical_page": physical_page,
                        "local_page": 1,
                        "content": part,
                        "chunk_no": physical_page * 1000 + offset // size,
                        "chunk_id": chunk_id,
                    }
                )
                selected = args.get("extraction_page_numbers")
                if selected is not None and physical_page not in selected:
                    # Index all pages, invoke the LLM only on the reviewed subset.
                    records[-1] = chunk_record(records[-1])
        return ProcessResult(
            records=records, metrics={"input_rows": len(batch.records), "output_rows": len(records)}
        )


class AIExtractor:
    def process(self, batch, context):
        structured = getattr(context, "structured_outputs", None)
        expected = {i for i, row in enumerate(batch.records) if row["record_type"] == "home.page.v1"}
        if structured is None or len(structured.items) != len(expected):
            raise ValueError("authorized_structured_outputs_required")
        items = {item.record_index: item for item in structured.items}
        if set(items) != expected:
            raise ValueError("structured_batch_alignment_invalid")
        records = []
        accepted_count = rejected_count = 0
        seen_entities = set()
        for index, row in enumerate(batch.records):
            if row["record_type"] == "home.chunk.v1":
                records.append(row)
                continue
            item = items[index]
            text = row["content"]
            if (
                item.source_id != str(row["source_id"])
                or item.source_revision != row["source_revision"]
                or item.input_sha256 != hashlib.sha256(text.encode()).hexdigest()
            ):
                raise ValueError("structured_provenance_mismatch")
            output = {"entities": []}
            # A request is one page window, locally numbered 1. The actual physical
            # page comes only from the authenticated connector, never from the LLM.
            for entity in item.output["entities"]:
                if entity["evidence"]["page"] != 1:
                    rejected_count += 1
                    continue
                output["entities"].append(
                    {**entity, "evidence": {**entity["evidence"], "page": row["physical_page"]}}
                )
            accepted, rejected = ground_extraction(
                output,
                text=text,
                physical_page=row["physical_page"],
                source_id=row["document_source_id"],
                source_revision=row["document_fingerprint"],
                paperless_id=row["paperless_document_id"],
                run_id=context.run_id,
                model_revision=canonical_revision(structured.model_revision),
            )
            rejected_count += len(rejected)
            for entity in accepted:
                if entity["entity_id"] in seen_entities:
                    continue
                seen_entities.add(entity["entity_id"])
                accepted_count += 1
                if entity["documentary_status"] in {"unknown", "conflict"}:
                    entity["record_type"] = "home.proposal.v1"
                entity["document_source_id"] = entity.pop("source_id")
                entity["document_fingerprint"] = entity.pop("source_revision")
                entity["source_id"] = row["source_id"]
                entity["source_revision"] = row["source_revision"]
                records.append(entity)
            records.append(chunk_record(row))
        return ProcessResult(
            records=records,
            metrics={
                "input_rows": len(batch.records),
                "output_rows": len(records),
                "accepted_records": accepted_count,
                "rejected_records": rejected_count,
                "pending_records": accepted_count,
            },
        )


class EmbeddingProjection:
    def process(self, batch, context):
        embedded = context.embedding
        if embedded is None:
            raise ValueError("authorized_embedding_batch_required")
        indexes = getattr(embedded, "record_indexes", None)
        expected = [i for i, row in enumerate(batch.records) if row["record_type"] == "home.chunk.v1"]
        if indexes != expected or len(embedded.vectors) != len(indexes):
            raise ValueError("authorized_embedding_alignment_required")
        by_index = dict(zip(indexes, embedded.vectors, strict=True))
        records = []
        for index, row in enumerate(batch.records):
            records.append(row)
            if row["record_type"] == "home.chunk.v1":
                records.append(
                    {
                        "record_type": "home.embedding.v1",
                        "source_id": row["source_id"],
                        "source_revision": row["source_revision"],
                        "document_source_id": row["document_source_id"],
                        "document_fingerprint": row["document_fingerprint"],
                        "chunk_id": row["id"],
                        "model_key": f"ollama:{embedded.model_id}@{canonical_revision(embedded.model_revision)}:{embedded.dimensions}",
                        "embedding": by_index[index],
                    }
                )
        return ProcessResult(
            records=records, metrics={"input_rows": len(batch.records), "output_rows": len(records)}
        )
