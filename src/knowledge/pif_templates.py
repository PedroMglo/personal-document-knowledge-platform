"""Pure, domain-owned Typed Output routing; contains no I/O or PIF executor."""

import copy


def typed_destinations(adapter, schemas, sink_ref):
    if adapter not in {"home", "generic"}:
        raise ValueError("Explicit adapter routing contract required")
    prefix = "home" if adapter == "home" else "document"
    definitions = [
        ("chunks", "documents", "chunks", {
            "id": "id", "source_id": "document_source_id", "chunk_no": "chunk_no",
            "page_no": "page_no", "content": "content", "content_hash": "content_hash"}, []),
        ("embeddings", "search", "chunk_embeddings", {
            "chunk_id": "chunk_id", "model_key": "model_key", "embedding": "embedding"}, ["embedding"]),
    ]
    if adapter == "home":
        mapping = {key: key for key in [
            "record_type", "entity_id", "source_hash", "paperless_document_id", "physical_page",
            "evidence_quote", "evidence_start", "evidence_end", "validation_state",
            "documentary_status", "extraction_run_id", "model_revision", "payload"]}
        mapping.update(source_id="document_source_id", source_revision="document_fingerprint")
        for kind, table in [("room", "documented_rooms"), ("material", "documented_materials"),
                            ("equipment", "documented_equipment"), ("energy", "documented_energy"),
                            ("maintenance", "documented_maintenance"), ("relation", "documented_relations"),
                            ("proposal", "ai_pending_entities")]:
            definitions.append((kind, "ingestion" if kind == "proposal" else "core", table, mapping, []))
    else:
        mapping = {key: key for key in ["id", "entity_kind", "proposed_data", "evidence", "state",
                                       "source_fingerprint", "proposal_key", "provenance_available"]}
        mapping["source_id"] = "document_source_id"
        definitions.append(("facts", "ingestion", "proposals", mapping, []))
    datasets, targets = {}, []
    for name, schema, table, mapping, vectors in definitions:
        record_type = prefix + "." + ("fact" if name == "facts" else name.removesuffix("s")
                                      if name in {"chunks", "embeddings"} else name) + ".v1"
        dataset = "home." + name if adapter == "home" else name
        datasets[dataset] = {"schema": schema, "table": table, "columns": list(mapping),
                             "record_types": [record_type],
                             "record_schemas": {record_type: copy.deepcopy(schemas[record_type])},
                             "vector_columns": vectors, "partitioning": "source"}
        targets.append({"id": name, "connection_ref": sink_ref, "dataset_ref": dataset,
                        "mode": "upsert", "mapping": dict(mapping), "record_types": [record_type]})
    return datasets, targets


def pipeline_template(domain, targets, *, version="1.1.0"):
    name = "home" if domain["adapter"] == "home" else "document"
    refs = domain["proposed_connection_refs"]
    return {
        "api_version": "pif/pipeline/v2", "kind": "pipeline",
        "project_id": domain["proposed_project"], "pipeline_id": domain["proposed_pipeline"],
        "revision": 1, "source": {"type": "paperless", "connection_ref": refs["paperless"]},
        "execution": {"profile": "source", "units_per_claim": 1}, "reprocessing": "snapshot",
        "policy": {"default": "deny", "classification_scopes": ["technical"],
                   "source_selectors": {"all": True}},
        "processors": [
            {"use": f"knowledge.{name}-prepare@{version}", "with": {
                "source_refs": {}, "single_page_only": False, "chunk_size": 1600}},
            {"use": f"knowledge.{name}-ai@{version}", "with": {
                "provider_ref": refs["llm"], "field": "content"}},
            {"use": f"knowledge.{name}-embeddings@{version}", "with": {
                "provider_ref": refs["embedding"], "field": "content"}},
        ], "targets": targets,
    }
