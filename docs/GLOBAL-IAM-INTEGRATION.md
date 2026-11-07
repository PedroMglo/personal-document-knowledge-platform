# Global IAM and Tailscale integration (proposed)

> Planeamento histórico, substituído pela missão integral. IAM global não é
> dependência de arranque. Consultar SECURITY.md e TAILSCALE.md para o contrato atual.

**Ownership rule:** The Home Knowledge Hub is a client of a separate global repository, `personal-iam-control-plane`. It must never define another global IdP, manage unrelated projects or alter sysworkspace host routing/firewall.

## Intended network exposure

- Publish Paperless UI, Home Knowledge API and MCP only through private Tailscale access (prefer Serve initially; stable Tailscale Services once multi-host needs arise). No Funnel/public listener.
- Keep PostgreSQL, Valkey, embeddings workers and Paperless's internal API backend non-public. Keep local loopback/private container endpoints and validate all accessible port bindings.
- Apply Tailscale **grants** for connectivity, plus authentik OIDC OAuth scopes/audience and application-level document/room/tool authorization. Tailscale device access alone is insufficient.

## Agent access contract

- Separate OAuth service client for each agent/installation. No blanket shared Pets credential.
- All MCP tools require verified tokens with right issuer, signature, expiry and audience; scoped `home:read`, `home:search`, `home:maintenance:propose` etc, with independent resource checks per room and document visibility.
- Default agents to read-only. Mutations require dedicated approval and audit. No agent direct PostgreSQL superuser/role, arbitrary SQL or Paperless admin token.
- Legacy apps with no OIDC can use authentik proxy/forward-auth as explicitly tested; backend must only accept trusted proxy identity headers.
- Sensitive legal/financial docs excluded from broad retrieval by default; never let semantic search return unapproved sources.

## Native database grants

- Schema per room is an organizational view, **not an authorization boundary**. Native roles, grants, owner privileges and potentially PostgreSQL RLS must be designed, tested and verified.
- `home_api` and `home_ingester` service roles have limited native privileges. A future global IAM PostgreSQL adapter may reconcile explicitly approved native grants through a narrow service role. PostgreSQL enforces them; central registry stores desired/observed state.

## Adoption sequence

1. Audit `sysworkspace`, current Tailscale policy and the external `automation-stack` for overlap (read-only).
2. Deploy the global IdP separately with recovery and private exposure.
3. Register Home Knowledge Hub as an OIDC client/resource in global catalog.
4. Implement auth middleware on API and MCP; unit/integration negative tests.
5. Publish private HTTPS endpoints through Tailscale; test authorized and unauthorized devices.
6. Only then enable ingestion/agents to consume real home data.

See neighboring repository architecture `personal-iam-control-plane` for cross-project policy governance.
