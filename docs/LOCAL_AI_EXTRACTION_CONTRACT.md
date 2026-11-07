# Domain-owned local AI contract

LLM response: contracts/home-ai-extraction-v1.schema.json. Every request supplies
one verified physical PDF page or bounded page chunk, never guessed page mapping.
The response is entities[], with kind room/material/equipment/energy/maintenance/
relation, nullable manufacturer/model/reference/room/value/unit, status
documented/planned/unknown/conflict and a literal evidence quote. The LLM sees
one page window and numbers it 1. Trusted code verifies that local page number
and attaches the authenticated connector's physical page to the final output. A schema
is only structure: consumer validation must additionally prove the quote exists
on the supplied page window and concrete make/model/reference values occur in evidence.
No response can claim physical installation confirmed; human verification is separate.

Trusted envelope fields are attached by worker/plugin from authenticated source:
PIF source_id/source_revision are preserved exactly for the router's lineage
fence. document_source_id is the canonical Knowledge source UUID;
document_fingerprint is the verified whole-document text SHA256. Explicit target
mappings project these to SQL source_id/source_revision. They must not replace
the upstream PIF lineage fields. Other attached fields are paperless_document_id,
source_hash, extraction_run_id and model_revision. The raw PIF page revision is
checked against the worker batch before transformation. source_hash is SHA256
of the exact input page window. The LLM
does not choose these, a database, SQL, schema or table.

The external domain processor emits record_type home.room.v1/home.material.v1/
home.equipment.v1/home.energy.v1/home.maintenance.v1/home.relation.v1 or
home.proposal.v1. Each typed record has entity_id, paperless_document_id,
source_revision, physical_page, evidence_quote, validation_state='proposed',
documentary_status and domain-specific payload. IDs are deterministic; ambiguous
locations stay proposals rather than creating a fabricated physical division.
PIF connection/target contracts, not the model, resolve each record_type.

Chunks and embeddings are distinct home.chunk.v1 and home.embedding.v1 outputs.
The domain supplies approved column mappings, constraints and migrations before
PIF delivery. All source text, generated payloads and evaluation references stay
in private local files; public reports contain only aggregate technical evidence.

Knowledge implements the schema, instructions, external processor, migrations and
consumer validation. PIF owner implements the mediated local generation capability,
typed routing admission, worker transport and regression tests. No parallel ETL.
