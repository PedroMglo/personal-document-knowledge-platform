from __future__ import annotations

import os
import secrets
import time
from collections import defaultdict, deque
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import Field

from . import home
from .auth import Denied, authenticate
from .config import Registry, Strict
from .db import ROOT, connection
from .documentary_review import DocumentaryReview, review_documentary
from .local_ai import LocalAIUnavailable
from .paperless import SourceUnavailable
from .query import QueryService


class SearchRequest(Strict):
    query: str = Field(min_length=1, max_length=2000)
    mode: str = "hybrid"
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=1000)


class FederatedRequest(SearchRequest):
    domains: list[str] = Field(min_length=1, max_length=5)


class AnswerRequest(Strict):
    question: str = Field(min_length=1, max_length=2000)


class PortalSession(Strict):
    scopes: list[str]
    paperless_url: str | None


class ReviewRequest(Strict):
    decision: str
    asset_id: UUID | None = None
    resolve_conflict: bool = False
    index_batch_id: UUID | None = None


class Hint(Strict):
    paperless_document_id: int


class MoveRequest(Strict):
    room_id: UUID


class LinkRequest(Strict):
    paperless_document_id: int
    kind: str
    entity_id: UUID


def create_app(registry: Registry | None = None) -> FastAPI:
    registry = registry or Registry.load()
    app = FastAPI(title="Private Knowledge API", version="1.0.0", docs_url=None, redoc_url=None)
    buckets = defaultdict(deque)
    bearer = HTTPBearer(
        auto_error=False, description="Private identity token with domain and operation scopes"
    )

    def service(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if credentials is None:
            raise HTTPException(401, "Bearer authentication required", headers={"WWW-Authenticate": "Bearer"})
        principal = authenticate(credentials.credentials)
        now = time.monotonic()
        bucket = buckets[principal.id]
        while bucket and bucket[0] < now - 60:
            bucket.popleft()
        if len(bucket) >= 120:
            raise HTTPException(429, "Rate limit exceeded")
        bucket.append(now)
        return QueryService(registry, principal)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        if int(request.headers.get("content-length", "0")) > 65536:
            return JSONResponse({"detail": "Request too large"}, status_code=413)
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; style-src 'self'; "
                "script-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            }
        )
        return response

    @app.exception_handler(Denied)
    async def denied(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=403)

    @app.exception_handler(SourceUnavailable)
    async def unavailable(request, exc):
        return JSONResponse({"detail": "Source authorization unavailable; retry later"}, status_code=503)

    @app.exception_handler(LocalAIUnavailable)
    async def local_ai_unavailable(request, exc):
        codes = {
            "Generated citation failed source validation": "citation_invalid",
            "Grounded response requires citations": "citations_required",
            "Local output schema invalid": "schema_invalid",
            "Conflict requires evidence for both alternatives": "conflict_evidence_missing",
            "Local output JSON invalid": "json_invalid",
            "Local runtime protocol invalid": "protocol_invalid",
            "Local runtime HTTP failure 503": "runtime_http_503",
        }
        return JSONResponse(
            {
                "detail": "Approved local inference unavailable; no fallback",
                "error_code": codes.get(str(exc), "local_inference_unavailable"),
            },
            status_code=503,
        )

    @app.exception_handler(ValueError)
    async def bad_request(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(psycopg.Error)
    async def database_error(request, exc):
        return JSONResponse(
            {"detail": "Database operation failed; inspect private diagnostics"}, status_code=503
        )

    @app.get("/healthz")
    def health():
        return {"status": "alive"}

    @app.get("/v1/domains")
    def domains(s=Depends(service)):
        return s.domains()

    @app.get("/v1/session", response_model=PortalSession)
    def session(s=Depends(service)):
        public_url = os.environ.get(registry.paperless_public_env)
        if public_url:
            parsed = urlsplit(public_url)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                public_url = None
        return {
            "scopes": sorted(s.principal.scopes),
            "paperless_url": public_url,
        }

    @app.post("/v1/domains/{domain}/search")
    def search(domain: str, body: SearchRequest, s=Depends(service)):
        return s.search(domain, **body.model_dump())

    @app.post("/v1/domains/{domain}/answer")
    def grounded_answer(domain: str, body: AnswerRequest, s=Depends(service)):
        from .answers import answer

        return answer(s, domain, body.question)

    @app.get("/v1/domains/{domain}/entities/search")
    def search_entities(
        domain: str,
        query: str = Query(min_length=1, max_length=2000),
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=1000),
        s=Depends(service),
    ):
        from .adapters import adapter

        d = s.domain(domain)
        plugin = adapter(d.adapter)
        if "entity_search" not in plugin.capabilities() or not callable(
            getattr(plugin, "search_entities", None)
        ):
            raise ValueError("This domain does not provide structured entity search")
        return plugin.search_entities(s, d, query, limit, offset)

    @app.post("/v1/search/federated")
    def federated(body: FederatedRequest, s=Depends(service)):
        if not body.domains or len(set(body.domains)) > 5:
            raise ValueError("Explicitly request 1–5 domains")
        for domain in body.domains:
            s.domain(domain)
        return {d: s.search(d, **body.model_dump(exclude={"domains"})) for d in dict.fromkeys(body.domains)}

    @app.get("/v1/domains/{domain}/sources/{document_id}")
    def evidence(domain: str, document_id: int, s=Depends(service)):
        return s.evidence(domain, document_id)

    @app.get("/v1/domains/{domain}/proposals")
    def proposals(domain: str, limit: int = 50, offset: int = 0, s=Depends(service)):
        return s.proposals(domain, limit, offset)

    @app.get("/v1/domains/{domain}/documented-entities")
    def documented_entities(
        domain: str,
        kind: str | None = None,
        room: str | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
        s=Depends(service),
    ):
        from .adapters import adapter

        d = s.domain(domain)
        if "inventory" not in adapter(d.adapter).capabilities():
            raise ValueError("This domain does not provide home documentary entities")
        return s.documented_entities(domain, kind=kind, room=room, query=query, limit=limit, offset=offset)

    @app.post("/v1/domains/{domain}/proposals/{proposal_id}/review")
    def review(domain: str, proposal_id: UUID, body: ReviewRequest, s=Depends(service)):
        from .adapters import adapter

        d = s.domain(domain, "review")
        review_hook = getattr(adapter(d.adapter), "review_proposal", None)
        options = body.model_dump(exclude={"index_batch_id"})
        if body.index_batch_id is not None:
            if d.adapter != "generic":
                raise ValueError("This review does not accept a generic index generation")
            options["index_batch_id"] = body.index_batch_id
        if callable(review_hook):
            return review_hook(s, d, proposal_id, **options)
        return home.review(s, domain, proposal_id, **options)

    @app.get("/v1/domains/{domain}/facts")
    def documentary_facts(
        domain: str, state: str = "confirmed", limit: int = 50, offset: int = 0, s=Depends(service)
    ):
        from .adapters import adapter

        d = s.domain(domain)
        hook = getattr(adapter(d.adapter), "documentary_facts", None)
        if not callable(hook):
            raise ValueError("This domain provides documentary entities through its own model")
        return hook(s, d, state, limit, offset)

    @app.post("/v1/domains/{domain}/documented-entities/{entity_id}/review")
    def documentary_review(domain: str, entity_id: UUID, body: DocumentaryReview, s=Depends(service)):
        return review_documentary(s, domain, entity_id, body)

    @app.get("/v1/domains/{domain}/inventory")
    def inventory(domain: str, room: str | None = None, limit: int = 50, offset: int = 0, s=Depends(service)):
        return home.inventory(s, domain, room, limit, offset)

    @app.get("/v1/domains/{domain}/maintenance")
    def maintenance(
        domain: str, room: str | None = None, limit: int = 50, offset: int = 0, s=Depends(service)
    ):
        return home.maintenance(s, domain, room, limit, offset)

    @app.post("/v1/domains/{domain}/assets")
    def asset(domain: str, body: home.AssetInput, s=Depends(service)):
        return home.insert_entity(s, domain, "asset", body.model_dump())

    @app.post("/v1/domains/{domain}/finishes")
    def finish(domain: str, body: home.FinishInput, s=Depends(service)):
        return home.insert_entity(s, domain, "finish", body.model_dump())

    @app.post("/v1/domains/{domain}/issues")
    def issue(domain: str, body: home.IssueInput, s=Depends(service)):
        return home.insert_entity(s, domain, "issue", body.model_dump())

    @app.get("/v1/domains/{domain}/issues")
    def issues(
        domain: str,
        room: str | None = None,
        limit: int = Query(default=50, ge=1, le=100),
        offset: int = Query(default=0, ge=0, le=1000),
        s=Depends(service),
    ):
        d = home.home_domain(s, domain)
        with connection(d.dsn()) as conn:
            return conn.execute(
                "SELECT i.* FROM core.issues i JOIN core.rooms r ON r.id=i.room_id "
                "WHERE (%s::text IS NULL OR r.slug=%s) ORDER BY reported_at DESC,i.id LIMIT %s OFFSET %s",
                (room, room, limit, offset),
            ).fetchall()

    @app.post("/v1/domains/{domain}/maintenance")
    def intervention(domain: str, body: home.MaintenanceInput, s=Depends(service)):
        return home.insert_entity(s, domain, "maintenance", body.model_dump())

    @app.post("/v1/domains/{domain}/assets/{asset_id}/move")
    def move(domain: str, asset_id: UUID, body: MoveRequest, s=Depends(service)):
        return home.move_asset(s, domain, asset_id, body.room_id)

    @app.post("/v1/domains/{domain}/links")
    def link(domain: str, body: LinkRequest, s=Depends(service)):
        return home.link_document(s, domain, body.paperless_document_id, body.kind, body.entity_id)

    @app.get("/v1/status")
    def status(s=Depends(service)):
        if "admin" not in s.principal.scopes:
            raise Denied("Administrative scope required")
        with connection(os.environ[registry.control_dsn_env]) as conn:
            return {
                "routes": conn.execute(
                    "SELECT domain_id,state,count(*) FROM document_routes "
                    "WHERE domain_id=ANY(%s) GROUP BY domain_id,state",
                    (list(s.principal.domains),),
                ).fetchall(),
                "jobs": conn.execute(
                    "SELECT domain_id,state,count(*) FROM outbox "
                    "WHERE domain_id=ANY(%s) GROUP BY domain_id,state",
                    (list(s.principal.domains),),
                ).fetchall(),
                "pif_runs": conn.execute(
                    "SELECT domain_id,state,count(*) FROM pif_dispatches "
                    "WHERE domain_id=ANY(%s) GROUP BY domain_id,state",
                    (list(s.principal.domains),),
                ).fetchall(),
                "disk_free_bytes": __import__("shutil").disk_usage(ROOT).free,
                "last_checks": conn.execute(
                    "SELECT domain_id,max(checked_at) AS last_verified_at "
                    "FROM document_routes WHERE domain_id=ANY(%s) GROUP BY domain_id",
                    (list(s.principal.domains),),
                ).fetchall(),
                "failures": conn.execute(
                    "SELECT domain_id,error_code,count(*) FROM outbox "
                    "WHERE state='failed' AND domain_id=ANY(%s) GROUP BY domain_id,error_code",
                    (list(s.principal.domains),),
                ).fetchall(),
            }

    @app.post("/v1/admin/reindex/{domain}/{document_id}")
    def reindex(domain: str, document_id: int, s=Depends(service)):
        d = s.domain(domain, "admin")
        with connection(d.dsn()) as conn:
            conn.execute(
                "UPDATE documents.sources SET indexed_profile=NULL,state='pending',reindex_nonce=gen_random_uuid() WHERE paperless_id=%s",
                (document_id,),
            )
        return {"state": "scheduled_for_next_reconciliation"}

    @app.post("/v1/hooks/paperless", status_code=202)
    def webhook(body: Hint, authorization: str = Header(default="")):
        expected = os.environ.get("KNOWLEDGE_WEBHOOK_TOKEN", "")
        if not expected or not secrets.compare_digest(authorization, f"Bearer {expected}"):
            raise HTTPException(401, "Invalid webhook credentials")
        if body.paperless_document_id <= 0:
            raise ValueError("Invalid document id")
        with connection(os.environ[registry.control_dsn_env]) as conn:
            conn.execute("INSERT INTO webhook_hints(paperless_id) VALUES(%s)", (body.paperless_document_id,))
        return {"accepted": True}

    @app.get("/v1/openapi.json")
    def schema(s=Depends(service)):
        return app.openapi()

    @app.get("/")
    def ui():
        return FileResponse(ROOT / "web/index.html")

    @app.get("/app.js")
    def ui_js():
        return FileResponse(ROOT / "web/app.js", media_type="application/javascript")

    @app.get("/style.css")
    def ui_css():
        return FileResponse(ROOT / "web/style.css", media_type="text/css")

    # Disable automatic unauthenticated OpenAPI route.
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", None) != "/openapi.json"]
    return app
