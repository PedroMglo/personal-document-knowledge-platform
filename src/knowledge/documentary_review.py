"""Human documentary decisions; no automatic claim of physical installation."""

from uuid import UUID

from pydantic import Field, model_validator

from .auth import Denied
from .config import Strict
from .db import connection
from .home import home_domain


class DocumentaryReview(Strict):
    record_type: str = Field(
        pattern=r"^home\.(room|material|equipment|energy|maintenance|relation|proposal)\.v1$"
    )
    index_batch_id: UUID | None = None
    pif_project: str | None = Field(default=None, min_length=1, max_length=128)
    pif_pipeline: str | None = Field(default=None, min_length=1, max_length=128)
    pif_target: str | None = Field(default=None, min_length=1, max_length=128)
    extraction_run_id: str | None = Field(default=None, min_length=1, max_length=128)
    decision: str = Field(pattern=r"^(documentary_confirmed|rejected|conflict)$")
    room_id: UUID | None = None
    asset_id: UUID | None = None
    finish_id: UUID | None = None

    @model_validator(mode="after")
    def explicit_link(self):
        legacy = (self.pif_project, self.pif_pipeline, self.pif_target, self.extraction_run_id)
        if (self.index_batch_id is not None and any(legacy)) or (self.index_batch_id is None and not all(legacy)):
            raise ValueError("Choose one documentary generation")
        links = sum(value is not None for value in (self.room_id, self.asset_id, self.finish_id))
        if links > 1 or (links and self.decision != "documentary_confirmed"):
            raise ValueError("Choose at most one inventory link for a documentary confirmation")
        if self.room_id and self.record_type != "home.room.v1":
            raise ValueError("Only a room proposal can link to a room")
        if self.asset_id and self.record_type != "home.equipment.v1":
            raise ValueError("Only equipment can link to an asset")
        if self.finish_id and self.record_type != "home.material.v1":
            raise ValueError("Only material can link to a finish")
        return self


def review_source(conn, service, permitted, entity_id, body):
    if body.index_batch_id is not None:
        return conn.execute(
            "SELECT s.id AS source_id,d.documentary->>'documentary_status' AS documentary_status "
            "FROM documents.sources s JOIN ingestion.index_documentary_records d ON d.batch_id=s.index_batch_id "
            "WHERE s.state='active' AND d.entity_id=%s AND d.record_type=%s AND d.batch_id=%s "
            "AND (s.id::text,s.content_fingerprint,s.metadata_revision,s.index_batch_id::text) "
            "IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[],%s::text[])) FOR UPDATE OF s",
            (entity_id, body.record_type, body.index_batch_id, *service.verified_index_arrays(permitted)),
        ).fetchone()
    return conn.execute(
        "SELECT e.* FROM core.documented_entities e JOIN documents.sources s ON s.id=e.source_id "
        "WHERE e.entity_id=%s AND e.record_type=%s AND e.pif_project=%s AND e.pif_pipeline=%s "
        "AND e.pif_target=%s AND e.extraction_run_id=%s AND s.activation_run_id=e.extraction_run_id "
        "AND s.state='active' AND s.index_batch_id IS NULL AND e.source_revision=s.content_fingerprint "
        "AND (s.id::text,s.content_fingerprint,s.metadata_revision) "
        "IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[])) "
        "AND EXISTS (SELECT 1 FROM documents.chunks c WHERE c.source_id=e.source_id "
        "AND c.page_no=e.physical_page AND c.content_hash=e.source_hash "
        "AND substring(c.content FROM e.evidence_start+1 FOR e.evidence_end-e.evidence_start)=e.evidence_quote) "
        "FOR UPDATE OF e,s",
        (
            entity_id,
            body.record_type,
            body.pif_project,
            body.pif_pipeline,
            body.pif_target,
            body.extraction_run_id,
            *service.verified_arrays(permitted),
        ),
    ).fetchone()


def review_documentary(service, key, entity_id, body: DocumentaryReview):
    domain = home_domain(service, key, "review")
    permitted = service.authorized_sources(domain)
    # A linked inventory record is visible to the domain's inventory readers.
    # Restricted documents may be reviewed but cannot create an indirect link.
    if domain.sensitivity == "restricted" and any((body.room_id, body.asset_id, body.finish_id)):
        raise Denied("Restricted source requires a separate inventory sharing decision")
    with connection(domain.dsn()) as conn:
        row = review_source(conn, service, permitted, entity_id, body)
        if row is None:
            raise Denied("Current documentary source unavailable or unauthorized")
        if body.decision == "documentary_confirmed" and row["documentary_status"] in {"unknown", "conflict"}:
            raise ValueError("Resolve unknown or contradictory evidence before confirmation")
        from psycopg import sql

        for kind, target, table, field in (
            ("room", body.room_id, "room_links", "room_id"),
            ("asset", body.asset_id, "asset_links", "asset_id"),
            ("finish", body.finish_id, "finish_links", "finish_id"),
        ):
            if target is None:
                continue
            canonical = {"room": "rooms", "asset": "assets", "finish": "finishes"}[kind]
            if not conn.execute(
                sql.SQL("SELECT id FROM core.{} WHERE id=%s FOR UPDATE").format(sql.Identifier(canonical)),
                (target,),
            ).fetchone():
                raise ValueError("Choose an existing inventory record")
            conn.execute(
                sql.SQL("INSERT INTO documents.{}(source_id,{}) VALUES(%s,%s) ON CONFLICT DO NOTHING").format(
                    sql.Identifier(table), sql.Identifier(field)
                ),
                (row["source_id"], target),
            )
        if body.index_batch_id is not None:
            result = conn.execute(
                "INSERT INTO ingestion.index_documentary_reviews"
                "(batch_id,record_type,entity_id,decision,actor,room_id,asset_id,finish_id) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,decision,actor,created_at",
                (body.index_batch_id, body.record_type, entity_id, body.decision, service.principal.id,
                 body.room_id, body.asset_id, body.finish_id),
            ).fetchone()
        else:
            result = conn.execute(
                "INSERT INTO ingestion.documentary_reviews(source_id,record_type,pif_project,pif_pipeline,pif_target,"
                "entity_id,source_revision,extraction_run_id,decision,actor,room_id,asset_id,finish_id) "
                "VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id,decision,actor,created_at",
                (row["source_id"], row["record_type"], row["pif_project"], row["pif_pipeline"], row["pif_target"],
                 entity_id, row["source_revision"], row["extraction_run_id"], body.decision, service.principal.id,
                 body.room_id, body.asset_id, body.finish_id),
            ).fetchone()
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES(%s,%s,'documentary_review',%s)",
            (service.principal.id, body.decision, str(result["id"])),
        )
    return {**result, "verification": "documentary_decision_not_physical_confirmation"}
