# Generic documentary processors

Official PIF SDK plugins, independent of home inventory or room schemas. No
network, filesystem, database credentials, inference runtime or routing engine.
PIF mediates generation/embeddings and resolves approved target contracts.

Prepare emits verified page windows/chunks; Extract consumes structured_outputs,
checks lineage, hash, literal evidence and subject/value grounding, then emits
document.fact.v1 proposals. Embeddings emits document.embedding.v1 from the
worker embedding batch. The model cannot choose SQL destinations or source IDs.

Release1.0.0 was built, published, approved, deployed and executed with PIF0.3.2,
Qwen3 8B GPU and Qwen3 Embedding0.6B GPU. Actual independent generic PostgreSQL:
two astronomy facts, one chunk/vector1024, live ACL, review, MCP, revocation to
zero rows and reprocessing. These are synthetic-source integration results;
the separate home processor was used for the real private83-page document.

`configure_contracts.py` generates reviewed manifests and record schemas. Build
with the official PIF CLI; bind the exact wheel hash before publication. Existing
publish releases are immutable. Empty source_refs is supported for retraction.
Human review is stored separately by Knowledge and is bound to the current run.

## Source-scoped release 1.1.0

Published, approved, deployed and executed with frozen PIF0.5.0/SDK0.3.3.
The manifests declare batch_scope=source; the prepare processor rejects a
document ID different from the trusted source context. Earlier releases remain
immutable. See docs/PIF_0_5_VALIDATION.md for live Paperless, local GPU AI,
source partitions, recovery, SQL and independent REST/MCP results.

Generators now use the package SemVer and SDK0.3.3/source scope. They generate
review templates, not updates to an already published release. Any changed
instructions/manifest/code require a new SemVer and renewed approval; never
republish different bytes under1.1.0.
