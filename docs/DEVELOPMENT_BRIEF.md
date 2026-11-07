# Implementation brief for a coding agent (Codex or similar)

You are implementing the **Personal Document & Knowledge Platform** documented in `docs/MULTI_DOMAIN_ARCHITECTURE.md` and its first `home_knowledge` domain documented in `docs/ARCHITECTURE.md`. Its primary purpose is to organize one apartment's inventory, materials, documents, maintenance, and room-specific schemas. It is a **standalone local-first service**, not a component of the existing Pets/Coucou project. Prefer a simple, testable design to autonomous-agent complexity.

## Absolute boundaries

- Do not connect to, migrate, update, or delete anything in an existing production PostgreSQL database without an explicit inspection and approval step. Never use shared owner/superuser credentials for runtime services.
- PostgreSQL **instance is existing**. Initially create only `paperless` and `home_knowledge` if approved. Future databases are opt-in; do not add a PostgreSQL container to Compose.
- Respect one `schema` per confirmed room. Room views must be generated from room registry, not hard-coded into application logic.
- Paperless remains independent: integrations must use its supported REST API and webhook actions, **never direct writes/reads** from private Paperless DB tables.
- The user has complex Fedora firewall/VPN/Tailscale configuration. Do not blindly change any host network or security settings. Do not publish ports publicly.
- Do not index legal, personal-ID, banking, deed or financial documents into an agent-visible embedding collection by default.
- Never silently trust LLM-generated facts: source-backed proposals, approval, reject, history, and unknown/conflict statuses are mandatory.
- Use migrations, static typing, linting, unit/integration tests, and a rollback path. Keep dependency/image versions pinned once the environment is confirmed.

## Deliverables by milestone

1. **M0: safe database bootstrap.** Verify compatibility and extensions; add least-privilege DDL for separate DB users; use managed migrations (Alembic or plain versioned SQL). Validate `001_foundation.sql` against a disposable local PostgreSQL+pgvector test instance, not the user's primary DB. Unit/integration test `add_room.py` (idempotent, safe identifiers, no cross-room leakage).
2. **M1: Paperless.** Parameterized container manifest using existing PostgreSQL, Valkey and volumes, tested for Fedora rootless/SELinux. Build or supply Portuguese Tesseract OCR language data. Confirm sample PDF import, OCR, API token, backup/export and restore.
3. **M2: ingestion.** Webhook receiver with auth, durable jobs in DB, retries/idempotency and periodic reconciler. Paperless REST client, chunker, version/checksum-aware replace and removal, Portuguese lexical indexing, local embedding adapter. Never fabricate page numbers.
4. **M3: house knowledge.** Parsing/structured extraction into proposals, review endpoints, mappings between assets and documents, automatic room views; maintain provenance and prevent duplicate assets. Build ten fixtures including bank documentation exclusion and conflicting material references.
5. **M4: consumption.** Read-only API and MCP tools for listing rooms/inventory, searching materials and documents, viewing issues and maintenance. Tests for cross-room joins, agent ACL, source references and deletion propagation.

## Tests to insist on

- Insert an oven in `core.assets` linked to `cozinha`: it appears in `cozinha.equipamentos` but not `sala.equipamentos`.
- Move oven's `room_id` in one transaction: no duplicated identity, room views update, prior maintenance history remains.
- Re-upload identical PDF: no duplicate source/chunks/embeddings/assets.
- Change PDF version: old chunks/embeddings cannot remain search-visible after a successful version commit.
- Delete document: reconciliation removes from indexes and records the history. Do not delete a separately confirmed piece of inventory on document deletion.
- Paperless restricted/legal document: never appears in general agent search, including materialized caches, log payloads, room views or MCP results.
- OCR missing Portuguese language: clear failed health check, not silent incorrect OCR.
- All returned AI answers include source IDs/page only if verified, and display uncertainty for unverified materials.
- Backup restored in disposable environment covers both PostgreSQL DBs and Paperless filesystem.

## Output of the first coding iteration

A runnable, **disposable** integration test environment with the schema and a Paperless sample workflow, a one-command test runner, environment preflight that does not mutate production, documentation, and a clear report of what is implemented versus pending. Do not connect the Pets until the standalone knowledge service and access model pass tests.

## Multi-domain priority, local-first access (updated v1.2)

**Do not implement global IAM now.** Use Paperless native login/object permissions, dedicated least-privilege PostgreSQL roles, and private Tailscale Serve when ready. Keep agents on an authenticated, read-only API/MCP with per-domain authorization; never expose raw SQL or paperless admin credentials.

After home works, prove generic routing with a **disposable synthetic second domain**, without creating additional production databases. Follow `docs/IMPLEMENTATION_PHASES.md`, `docs/PAPERLESS_TAXONOMY.md` and `config/domains.example.yaml`. Preserve the `sysworkspace` network and workload ownership boundaries.
