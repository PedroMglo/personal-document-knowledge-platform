# PIF-LOCAL-LLM-001 — mediated local extraction and typed routing

Owner: PIF session. Consumer: Personal Document & Knowledge Platform.
Observed commit: 1ab5a54b4c0cc905c87f88e530ff5117999d32ff (0.3.0).
No private document text, identities or credentials are included.

## Reproduction and observed behavior

1. Inspect pif_sdk.processors.ProcessorContext: only arguments and optional
   EmbeddingBatch are available, no local generation/structured output interface.
2. Publish a pure Python processor with capabilities.llm=true. Engine.plan()
   resolves with.provider_ref strictly to driver=embedding. Worker passes only
   embedding_batch(); Registry.execute enforces llm == (embedding is not None).
3. A processor cannot call loopback Ollama itself: sandbox deliberately denies
   socket/network. Do not relax this boundary or expose ambient secrets.
4. Writer.replace() currently maps the same output record list to every target;
   pipeline v2 has no demonstrated discriminator/schema-to-target routing here.

Expected: public, versioned PIF SDK/registry contract for a local-only, digest-pinned
LLM invocation, JSON Schema output validation, evidence-preserving typed results,
sanitized inference metrics and explicit per-type target contracts. The domain
package supplies extraction schema/instructions; LLM never selects SQL/destinations.

Actual: extraction path unavailable in current mediated SDK; direct invocation
would violate supported sandbox capabilities. No real extraction run was claimed.
Run ID: not admitted/available for this capability; existing embedding-only runs
do not prove structured generation. This is an integration gap, not a mock result.

## Requested correction and regression gates

- Propose supported mediated local generation transport (no cloud fallback).
- Reject remote/cloud Ollama entries and model digest changes; bounded context,
  output, timeout and fail-closed errors; no document/prompt logging.
- Provide inference counts/tokens/timing/runtime/model identity in sanitized audit.
- Version typed output and allowlisted type/schema/target mapping, preserving
  idempotency, target receipts, project isolation and source provenance.
- Test unavailable local LLM, malformed JSON, invented evidence, unknown processor,
  incompatible routing contract, retries/revocation, and two output kinds to two
  real PostgreSQL targets. Negative extraction-disabled control required.

Knowledge ownership: domain schemas, extraction instructions, validation criteria,
domain migrations and consumer tests. PIF core changes stay with PIF owner.
Host changes require explicit authorization and sysworkspace procedure/commit;
project environments, containers, models and data stay owned by each project.
Do not inspect or transmit real source documents to a cloud development agent.

Communication delivery is recorded separately after actual tool acknowledgement.
