# Implementation sequence — keep IAM for later

> Histórico v1.2. A ordem M0–M7 vigente está na missão integral; o estado observado
> e os testes reais estão em docs/VALIDATION.md.

The existing Home Knowledge Hub code is a **starter**, not a deployed system. No network/service/database state was changed by building this package. Implement as independently testable steps.

**M0 — Foundation:** Confirm existing PostgreSQL version/extensions and networking, check backups, build disposable DB test environment, validate the existing home migration and room views. Do not mutate the personal production PostgreSQL without inspection and approval. Validate role separation, Fedora SELinux, VPN coexistence.

**M1 — Document archive:** Deploy one Paperless and one Valkey broker with PostgreSQL database `paperless`, persistent files, Portuguese OCR, admin login and a restricted service identity. Import a synthetic PDF, verify OCR, metadata, versions, download and full export/restore. Expose UI via Tailscale Serve only after private-network testing.

**M2 — Generic routing:** Implement validated config registry `config/domains.example.yaml`; the router fetches Paperless API metadata, deny-by-default, produces jobs only for explicitly approved domain databases, and has reconciliation/backfill tools. No universal index or implicit replication. Tests for no route, single route, explicitly shared route and revoked route.

**M3 — Home knowledge:** Ingest house docs into `home_knowledge.documents`, `search`, `ingestion`; local embeddings and Portuguese FTS, domain-specific structured entity extraction with human review. Preserve house schemas and room views. Ensure document changes/deletes remove stale retrieval evidence.

**M4 — Access for agents:** Expose read-only authenticated home Knowledge API, then HTTP MCP. Use restricted tokens and Tailscale private exposure; avoid assigning DB users or Paperless administrator tokens to agents. Test authorized and unauthorized calls, document leakage, model hallucination, provenance and failed import retries. Global IAM integration stays deferred.

**M5 — Prove extensibility:** In a disposable environment, register a synthetic second domain (`sample_knowledge`) and show that its documents are indexed only there and not under home. No extra real production DB before needed.

Acceptance: reindex same document without duplication; index updates on version change; remove when routing label revoked/trashed/deleted; no sensitive docs in general search; restore complete; no modifications to sysworkspace routing/firewall; no unsupported cross-DB FK; Paperless never queried via internal tables; first working MCP can answer sample home questions with citations.
