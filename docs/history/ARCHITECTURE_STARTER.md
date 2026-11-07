# Home domain design — read together with MULTI_DOMAIN_ARCHITECTURE.md

> The platform-level decisions in `MULTI_DOMAIN_ARCHITECTURE.md` supersede any home-only scoping or IAM-as-prerequisite in this document. The home schema and SQL implementation remain the first target domain.

# Home Knowledge Hub: Technical Architecture v1.0

Date: 2026-10-30

Status: initial architecture; no deployment or integration implementation yet.
Scope: knowledge about a T2 apartment, organized by room, searchable from agents, and auditable.

## 1. Principles

1. **Single PostgreSQL instance, two logical databases.** Paperless uses `paperless`; our application uses `home_knowledge`. Database roles and backups are logically separated.
2. **One namespace (PostgreSQL schema) per physical room.** `cozinha.equipamentos`, `suite.materiais`, etc are read-only scoped views of normalized `core` tables. This is an intentional compromise: the user gets organized room schemas, while the canonical record for an appliance is not copied between rooms. Room-specific custom tables can be added later if genuinely necessary.
3. **Documents belong to Paperless; house facts belong to home_knowledge.** Never access/modify Paperless's private schema directly. Its REST API is the supported integration boundary.
4. **Provenance before automation.** Each automatically extracted claim is traceable to a source and reviewed/approved based on its risk; unknown values stay unknown. No guessed manufacturer, warranty or material.
5. **Local-first, privacy-aware, additive.** Do not break the user's existing PostgreSQL, VPN, Tailscale, home-network or firewall setup. A separate home services project may integrate with sysworkspace later, but this code makes no changes to that machine.

## 2. Deployment components

```mermaid
flowchart TB
    Input[Scanner / photos / PDF / manual] --> P[Paperless-ngx]
    Valkey[Valkey broker] --- P
    P -->|internal DB connection| PP[(PostgreSQL: paperless DB)]
    P -->|original files| Media[(Encrypted local media / backups)]
    P -->|Document Added/Updated webhook| Receiver[Webhook receiver]
    Receiver -->|idempotent enqueue| Queue[(home_knowledge.ingestion.jobs)]
    Reconcile[Periodic reconciler] -->|Paperless REST API| P
    Reconcile --> Queue
    Queue --> Worker[Ingestion worker]
    Worker -->|fetch content and metadata| P
    Worker --> Extract[Chunking + extraction + embedding model]
    Extract --> HK[(PostgreSQL: home_knowledge DB)]
    HK --> API[Knowledge API]
    API --> MCP[MCP server]
    MCP --> Pets[Pets / AI agents]
    API --> UI[Web / mobile interface]
```

**Paperless deployments need a Valkey/Redis-compatible broker**. Existing PostgreSQL host/port must be reachable from the container with a restricted role; rootless Fedora, SELinux and VPN/firewall need site-specific validation. Avoid new DB containers.

## 3. Logical structure of home_knowledge

- `core.properties`: a property (supports future second home).
- `core.rooms`: stable room IDs, display names and matching schema names.
- `core.assets`: inventory (TV, fridge, oven, router, bed, LED strips). Each has one current room, status and optional known make/model/warranty.
- `core.finishes`: materials/finishes (island worktop, floors, paint, skirting, windows). Can change over time; first version is a current-state register.
- `core.issues`: defects, inspection findings, status, priority, relations to assets/finishes.
- `core.maintenance`: completed work, cost, date, and related issue/asset.
- `documents.sources`: references to Paperless root ID/version/checksum/visibility. Not the originals.
- `documents.room_links`, `asset_links`, `finish_links`, `issue_links`: real FKs to avoid dangling links.
- `documents.chunks`: OCR snippets with order and **nullable** page location when page attribution is uncertain; Portuguese `tsvector` GIN index.
- `search.embedding_models` and `search.chunk_embeddings`: model-aware embeddings (`vector` extension). Can reindex model without discarding originals.
- `ingestion.jobs`: idempotent job state and retries.
- `ingestion.proposals`: machine-extracted facts with evidence and approval state.
- `audit.events`: append-oriented audit history, with application-enforced write boundaries (future DB hardening).

### Room-specific views

`scripts/add_room.py <slug> <display-name> <property-id>` inserts a `core.rooms` row and creates five views within that schema:

- `<room>.equipamentos` -> `core.assets`
- `<room>.materiais` -> `core.finishes`
- `<room>.ocorrencias` -> `core.issues`
- `<room>.manutencoes` -> `core.maintenance`
- `<room>.documentos` -> direct/indirect links to `documents.sources`

Example: `SELECT * FROM cozinha.materiais;` and `SELECT * FROM core.finishes;` are consistent. A moved asset changes `room_id` in one transaction, so the views automatically reflect its new room. An intervention keeps its historical room.

**Why not one physical set of tables per room?** That would duplicate migrations/constraints and complicate cross-room joins. Declarative partitions can occupy separate schemas, but have composite-key and DDL complexity, without measurable benefit for home-scale data.

## 4. Paperless configuration & taxonomy

- Official Paperless image with **external PostgreSQL** (`PAPERLESS_DBENGINE=postgresql`, host/name/user/pass) and a Valkey-compatible broker.
- Persist `/usr/src/paperless/data`, `/usr/src/paperless/media`, `/usr/src/paperless/consume`, `/usr/src/paperless/export` independently from the PostgreSQL DB. The consumption folder is an inbox, **not** the archival source of truth.
- OCR language `por`; ensure the Portuguese Tesseract language pack is installed. In rootless deployments do not set `PAPERLESS_OCR_LANGUAGES` at container runtime.
- Suggested **document tags**: `Casa/Tecnico`, `Casa/Restrito`, `Divisao/Cozinha`, `Divisao/Sala`, `Categoria/Manual`, `Categoria/Fatura`, `Categoria/Garantia`, `Categoria/Planta`.
- Suggested **custom fields**: manufacturer, model, asset reference (optional, for verified docs). Do not unnecessarily duplicate all normalized fields in Paperless.
- Tag-to-room mapping is a **suggestion**, not proof. Ingestion must reconcile mapping to stable `core.rooms.id`.
- No direct SQL SELECT/UPDATE to the Paperless DB from our worker. Use API with minimal permissions.

## 5. Ingestion, reconciliation, AI

**Webhook:** Document Added/Updated workflow action sends POST to receiver; authenticate with shared secret or bearer token at a private endpoint, validate allowed event and document ID, enqueue an idempotent job. Do not trust the webhook body as final truth.

**Worker:**

1. Fetch document by Paperless API, preferably requesting latest version + identifying fingerprint/checksum; apply an allowlist (approved technical docs).
2. Upsert `documents.sources` by Paperless ID; compare version/fingerprint, skip if unchanged.
3. Split text into manageable chunks with overlapping boundaries, preserving origin/section/page where known; avoid fake page numbers.
4. Generate embeddings locally; write `documents.chunks`, `search.chunk_embeddings` transactionally per source version. Vector dimension is model-specific; validate it in the service.
5. Extract structured proposals from texts and user-approved images (room, asset, material, maintenance instruction); record evidence and uncertainty in `ingestion.proposals`.
6. Apply deterministic or reviewed facts to `core` using upserts, controlled vocabularies and unique IDs. Do not treat model confidence alone as factual certainty.
7. Emit a minimal audit record. Reprocessing the same version must not duplicate assets/chunks.

**Reconciler:** periodically list documents via the Paperless API, detect missing notifications, new versions, and deletions. On deletion, remove/revoke searchable chunks and embeddings; preserve approved inventory entries only with a new verification state if their only evidence disappears.

**Not yet implemented in the starter:** webhook receiver, async worker, LLM extraction, embedding model, retry worker, permission engine, reconciliation and audit enforcement. They are next work packages.

## 6. Search and agent integration

Knowledge API endpoints proposed:

- `GET /v1/rooms`, `GET /v1/rooms/{slug}/assets`
- `GET /v1/assets/{id}`, `GET /v1/finishes/{id}`
- `GET /v1/issues?room=cozinha`, `GET /v1/maintenance?room=cozinha`
- `POST /v1/search` (room filter, full-text, pgvector similarity and provenance)
- `GET /v1/documents/{source-id}` (metadata, *authorized* link to Paperless)
- `GET /v1/proposals`, `POST /v1/proposals/{id}/approve` (authenticated, audit)

MCP tools proposed: `list_rooms`, `get_room_inventory`, `find_material`, `search_home_knowledge`, `get_document_source`, `list_issues`, `get_maintenance_history`. By default agent tools are **read-only**. Extractions and corrections require a dedicated write identity and review flow.

Ranking: start SQL lookup for exact make/model or ID; PostgreSQL Portuguese FTS for lexical match; pgvector cosine similarity for semantics; fuse results using a simple rank-fusion strategy and apply explicit room/sensitivity filters. Use exact vector search for initial tiny dataset, then benchmark HNSW after choosing the embedding model. Embedding generation is not built into pgvector.

## 7. Security and operations

- Distinct Postgres roles: `paperless_app` (only its DB), `home_migrator` (home schema DDL), `home_ingester` (authorized writes), `home_api` (limited SELECT and approved transactions), and `home_reader` (read-only). Fine-grained grants and SQL security tests are a required next step.
- Do not use the database superuser for application processes. Deny network/public access to DB and broker. On an existing Fedora setup, assess Podman/Docker network connectivity without weakening firewall/VPN rules.
- Split technical documentation from personal legal/financial documents. The technical search index should be allowlisted. Protect serial numbers, addresses and photos; avoid exposing them in logs/tool results.
- Require secret manager or permission-protected env files; private API, authenticated webhook and rate limits. DB schemas alone are **not** a permission boundary.
- Backup `paperless` database + Paperless media/data + `home_knowledge` database + deployment config/secrets separately. Verify restore quarterly. Have offsite encrypted copies (e.g. restic) to avoid single disk failure.
- Monitor task failures, import lag, OCR errors, embedding errors, unresolved proposals, vector freshness and disk usage.

## 8. Development increments and acceptance criteria

### M0. Environment + databases

- Inspect existing PostgreSQL version/extensions/backup and rootless container arrangement.
- Create isolated roles/DBs and run initial migration on `home_knowledge`.
- Register real rooms after confirming the floor plan; prove `cozinha.equipamentos` room filter and cross-room `core.assets` query work.

### M1. Paperless

- Deploy Paperless with Valkey and external DB.
- Import a **non-sensitive sample PDF** in Portuguese, verify OCR, metadata, retrieval and export/restore.

### M2. Synchronization + vectors

- Implement authenticated webhook, reconcile loop, worker, idempotent per-version chunks.
- Select and benchmark local Portuguese/multilingual embedding model; verify source citations and retrieval quality.
- Tests: rerun same PDF = no duplicates; update/delete reflected; failed job retried; restricted files not indexed.

### M3. Inventory + structured extraction

- Link document to room/material/asset with `documents.*_links`.
- AI proposes facts with evidence; approve/reject UI; no unreviewed unsafe cleaning claims.
- Test moving an asset between rooms without duplicate identities or lost maintenance history.

### M4. Agent access

- Expose authenticated read-only Knowledge API and MCP server.
- Evaluate ten practical home questions for correctness, provenance, response time and access control.
- Integrate Pets separately; no dependency on their current internals.

## 9. External references

- Paperless setup: https://docs.paperless-ngx.com/setup/
- Paperless config: https://docs.paperless-ngx.com/configuration/
- Paperless workflows: https://docs.paperless-ngx.com/usage/
- Paperless REST API: https://docs.paperless-ngx.com/api/
- Paperless backups: https://docs.paperless-ngx.com/administration/
- pgvector: https://github.com/pgvector/pgvector
- PostgreSQL schemas: https://www.postgresql.org/docs/current/ddl-schemas.html
- PostgreSQL partitioning: https://www.postgresql.org/docs/current/ddl-partitioning.html

### Optional rootless OCR build

`deploy/Containerfile.paperless-pt` installs Portuguese Tesseract data at image build time. Rootless Paperless cannot use `PAPERLESS_OCR_LANGUAGES` to install at startup. Set the service container user appropriately for host UID/GID, check SELinux volume labels and pin/test the base image before production. See official rootless setup documentation.
