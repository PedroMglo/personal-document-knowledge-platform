# Multi-domain document + knowledge platform — decision v1.2

> Histórico do starter. A missão integral e docs/RUNTIME_ARCHITECTURE.md descrevem
> a implementação atual: knowledge_control separado e execução ETL genérica na PIF.

**Scope:** local-first, central Paperless-ngx, existing PostgreSQL server, future domain-specific DBs, and agent-ready APIs/MCP. Central global IAM project is **deferred**.

## Topology and ownership

| Component | Owns / source of truth | Does not own |
|---|---|---|
| Paperless-ngx | Original/archived files, versions, OCR-derived text, metadata, document permissions and audit | A home's inventory, relations or all future project entities |
| PostgreSQL database `paperless` | Private Paperless application model | Our manually-created tables, indexes or triggers |
| Document Router | Routing definitions, events, retry/reconciliation scheduling | Source document contents or domain-specific entity schemas |
| Generic ingestion worker | Fetch from API, normalize, chunk, embed, upsert and handle deletion in target | An assumption that an OCR result proves all structured facts |
| `home_knowledge` | House entities/relations, room-specific read views, document links, chunk+vector index for approved home documents | Source PDFs or unrelated private documents |
| Future domain DB | Its own facts, provenance, index, permissions, backups | Other domains' data |
| Knowledge API / MCP | Authorization checks, bounded domain-scoped queries, response citations | Direct write/DB access handed to untrusted agents |

**Infrastructure:** One existing PostgreSQL *instance*; currently 2 logical DBs: `paperless` and `home_knowledge`. No new database server. Future databases only when there is a real domain.

The source files remain in persistent Paperless storage **outside PostgreSQL**. Paperless uses a Valkey/Redis-compatible broker. Multiple knowledge databases never imply multiple Paperless deployments.

## Domain routing — explicit and deny by default

1. Documents arrive in Paperless from web upload, phone/scanner, API or ingest directory. Paperless performs OCR, stores versions, and assigns metadata according to its workflows.
2. Paperless emits Document Added/Updated webhook actions as hints. A scheduled reconciler lists the API with a dedicated restricted service identity, notices missed changes, changes in metadata/versions, trash or deletion, and reconciles actual visibility.
3. The Router fetches canonical document metadata from the **Paperless REST API**, independently checks service identity/document access, and matches **configured allowlist rules** (for example `KB/Casa` + an approved sensitivity). No route -> no domain ingestion.
4. A routed document produces a durable job **in each destination DB** via its `ingestion` schema, keyed by document ID, source version/fingerprint, destination and routing-policy version. Each destination processes independently (eventual consistency, idempotent retries).
5. The generic worker extracts chunks and generates local embeddings; the domain-specific adapter extracts proposed entities with evidence for approval. Paperless remains authoritative for the actual document.
6. Updating a document, modifying its routing label, revoking access, moving it to trash, deleting it or changing permissions must revoke stale search visibility in affected domains. Webhooks alone are insufficient; reconcile periodically.

A document may be explicitly routed to more than one domain only if classification and permissions authorize this. In such a case each target has its own search index (derived cache). This is acceptable and makes domain isolation simple. Do not silently broadcast one document to every domain.

## Domain module contract

Each domain registration defines:

- immutable `domain_id`, DB DSN reference via *environment variable name*, and `enabled` flag;
- allowlist based on Paperless tags/metadata plus independent sensitivity/owner checks;
- schema/migration package, content chunking and embedding profile (may be shared for consistency);
- optional structured-fact extractor and reviewer; never auto-confirm uncertain facts;
- query capabilities and a future per-domain API/MCP adapter;
- versioned reconciliation cursor and per-target durable jobs.

Portable document source contract: `contracts/knowledge-source-v1.schema.json`. The `paperless_document_id` is an **external reference**, not a PostgreSQL FK. Foreign keys within `home_knowledge` work normally; PostgreSQL databases do not share native FK constraints. Cross-domain references/search must go through the service API rather than unsupported cross-DB joins.

## House DB and per-room schemas

`home_knowledge` retains its original design:

- Canonical tables in `core`: properties, rooms, assets, finishes, issues, maintenance;
- `documents`: Paperless source refs, chunks and relations to rooms/assets/finishes;
- `search`: pgvector embeddings, model metadata and hybrid SQL+vector retrieval;
- `ingestion`: per-destination idempotent queue, structured proposals;
- `audit`: changes and their provenance;
- **one schema per confirmed room** (`cozinha`, `sala`, `suite`, etc), initially read-only views of canonical data so moving an item does not clone it.

Room schemas are **organizational, not security boundaries**. Do not grant every agent direct DB access; expose bounded APIs. Domain DB is the isolation boundary for unrelated subject areas.

## Example flows

**Home document**: technical kitchen manual is tagged `KB/Casa`, marked eligible for indexing -> route to `home_knowledge` -> link to kitchen material and indexed sections -> agent searches home API, sees document source and verified evidence.

**Future vehicle document**: car manual marked `KB/Veiculos` -> route only to newly onboarded `vehicle_knowledge` -> no entry in home search.

**Unclassified / sensitive**: mortgage agreement, identity papers or unreviewed upload -> stored in Paperless with its native permissions, **not indexed into agent-visible knowledge**. A dedicated restricted domain may be designed later with separate explicit grants.

## API / MCP consumption

- For now, implement `/v1/domains/home/...` endpoints backed by `home_knowledge`. Expand to `/v1/domains/{domain_id}/search` only for registered, authorized domains.
- Limit response by domain, document visibility, sensitivity and explicit tool scope, **before** ranking results; avoid cross-domain leakage.
- MCP tools: `list_knowledge_domains`, `search_domain_knowledge`, `get_domain_document_source`, `get_home_inventory`, `get_home_maintenance` (all read-only). Never expose raw arbitrary SQL or a Paperless superuser token.
- Every sourced answer returns `paperless_document_id`, source version/fingerprint, excerpt, and exact page **only when reliably available**. The source link opens via Paperless under the *user's* permissions (do not generate unauthenticated public URLs).
- Site-specific agents can later request multi-domain search through an authenticated aggregator, not direct union of unrestricted indexes.

## Reliability and security

- Idempotent per `(source_system, document_id, target_domain, content_fingerprint, routing_revision)`; metadata-only changes also trigger permission/route reevaluation.
- Lifecycle: active -> pending update -> replaced; excluded/revoked/trash/deleted -> hidden immediately on detection and purge stale chunks/embeddings; source versions remain as audit metadata where lawful, not leaked text.
- Accept webhooks only from Paperless via internal-only endpoint with explicit authentication and restricted ports (Paperless may block localhost/private webhook addresses by default; test settings rather than disabling protection broadly). Full reconciliation is mandatory.
- Index a sample document before scaling; benchmark lexical, exact vector and hybrid results. `pgvector` stores vectors but does not compute embeddings.
- Back up Paperless DB + files + each knowledge DB separately and rehearse recovery. A database dump alone does not back up PDFs.
- Do not change pre-existing Fedora firewall/Proton/Tailscale routing. Paperless UI may be published **tailnet-only** with Tailscale Serve after reachability/security tests, never Funnel. Protect Paperless login independently. Other private runtime ports stay local/internal.

## Future growth: adding a new DB

1. Define the new domain's purpose, documents and sensitivity boundaries.
2. Provision its DB and restricted roles on the existing PostgreSQL instance after approval.
3. Apply its own migration package. Enable `pgvector` **in that database** only if semantic search is needed.
4. Register domain configuration and routing tag/metadata policy; verify Paperless service identity can see only intended documents.
5. Run an explicit historical backfill using its routed documents, without re-uploading PDFs.
6. Enable incremental sync, reconciler, backups, API and MCP scoped to the new domain.
7. Verify that unrelated databases never receive this domain's data and that deletion/reclassification propagates.

**No planned infrastructure additions:** global SSO/IAM, OpenFGA, central grants control panel, new PostgreSQL host, one Paperless instance per topic, an always-on vector service. These may be added only when justified.
