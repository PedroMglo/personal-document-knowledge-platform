# Home domain processors — official SDK integration

These processors use the official SDK and do not implement connectors, inference,
workers, registry or routing. The extractor uses the official
`ProcessorContext.structured_outputs` contract. Release1.0.2 was published,
approved, deployed and executed with PIF0.3.2/SDK0.3.1 on real documents.
The current1.0.3 wheel was built and source-verified; publication is a separate
operator step. It permits an empty approved-source envelope for retraction.

`PreparePages` accepts authenticated per-page connector records and approved domain
source envelopes. `AIExtractor` validates worker alignment, exact evidence and
grounded values, emits typed documentary proposals and chunks. The model numbers
its single-page input as 1; physical page attribution is attached by trusted code.
`EmbeddingProjection` consumes the worker embedding batch and emits separate
`home.embedding.v1` records. The PIF router chooses all destinations from allowlists.

`_grounding.py` must be byte-identical to `src/knowledge/ai_grounding.py` before
building the reviewed wheel. It is vendored to keep the plugin pure Python and
independent of the web application and native dependencies. There are no third
party processor dependencies; SDK v1 is supplied by the worker.

Build using the installed official PIF CLI, then run
`python -m scripts.pif_package_manifests` to verify wheel/source equality and bind
all three manifests to its SHA256. Publish/approve/deploy each manifest explicitly.
Do not replace an already-published version. See docs/PIF_INTEGRATION.md and the
root E2E report for actual runs, SQL counts, local GPU attestation and limitations.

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
