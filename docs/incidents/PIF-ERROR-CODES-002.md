# PIF-ERROR-CODES-002 — bounded embedding batch and sanitized diagnostics

Owner: PIF session. Consumer core: signed `4eaf211136097836fd88e5613e7b874c2dc38017`,
core 0.3.2 / SDK 0.3.1. Report delivered to the existing owner thread through the
installed Codex communication tool; delivery was acknowledged by the tool.
The owner's technical response is tracked separately.
No private source text, identities, names or credentials are included.

Run `06d95bee82354675bd8559f3f76b5cff`, private authorized validation:

- Real Paperless archived PDF: 83 physical pages; domain preparer: 144 chunks.
- Official PIF mediated local LLM: 16 calls, 16 JSON-validated outputs,
  17,784 input / 14,288 output tokens, about 348 seconds.
- CUDA verified, pinned Qwen3 8B, GPU allocation 6,559,502,464 bytes.
- Domain processor: 54 accepted proposals, 36 rejected outputs.
- No target confirmed; no private knowledge activated. Retry cancelled via SDK.

The first generic `execution_failed` audit hid the stage/cause. Inspection of
the full sanitized event sequence showed extraction succeeded and the failure
occurred before embeddings. Core `embedding_batch` rejects more than 100,000
numeric vector values in one request: 98 vectors × 1024 exceeds that limit.

Synthetic reproduction, no inference or private input:

```python
from pif.embedding import embedding_batch
embedding_batch({"config": {"provider": "fake", "dimensions": 1024}},
                ["synthetic"] * 98)
# Denied: embedding_batch_limit
```

Consumer workaround for the initial corpus: 4000-character windows yield 85
chunks (87,040 vector values). Extraction remains bounded to six entities per
response; model-selected SQL/destinations are forbidden. This does not solve
arbitrary corpus sizes or justify raising memory limits silently.

Requested owner changes: mediated bounded embedding batches preserving record
order, dimensions, aggregate metrics, cancellation/deadline and fail-closed
delivery; allowlisted error codes in `run_attempt_failed`, without source text,
raw exception messages, credentials or generated output. Never edit PIF core
from this repository. Repeat actual integration on the corrected immutable wheel.
