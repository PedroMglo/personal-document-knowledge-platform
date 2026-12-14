from __future__ import annotations

from datetime import date
from uuid import UUID

from psycopg.types.json import Jsonb
from pydantic import Field

from .adapters import adapter
from .auth import Denied
from .config import Strict
from .db import connection
from .query import QueryService

AUTHORIZED_FACTS = """
WITH authorized_facts AS (
 SELECT f.* FROM core.facts f
 LEFT JOIN ingestion.proposals p ON p.id=f.proposal_id
 LEFT JOIN documents.sources s ON s.id=p.source_id
 WHERE f.state<>'outdated' AND (f.proposal_id IS NULL OR (
   p.state IN ('confirmed','conflict') AND p.provenance_available
   AND p.source_fingerprint=s.content_fingerprint AND s.state='active'
   AND (s.id::text,s.content_fingerprint,s.metadata_revision)
       IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[]))
 ))
)
"""


class AssetInput(Strict):
    room_id: UUID
    name: str = Field(min_length=1, max_length=200)
    category: str = Field(min_length=1, max_length=100)
    manufacturer: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=200)
    acquired_on: date | None = None
    warranty_until: date | None = None
    serial_number: str | None = Field(default=None, max_length=200)


class FinishInput(Strict):
    room_id: UUID
    location: str = Field(min_length=1, max_length=200)
    material_type: str | None = Field(default=None, max_length=200)
    brand: str | None = Field(default=None, max_length=200)
    product_reference: str | None = Field(default=None, max_length=200)
    care_instructions: str | None = Field(default=None, max_length=2000)


class MaintenanceInput(Strict):
    room_id: UUID
    asset_id: UUID | None = None
    description: str = Field(min_length=1, max_length=2000)
    performed_on: date | None = None


class IssueInput(Strict):
    room_id: UUID
    asset_id: UUID | None = None
    finish_id: UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    priority: str = Field(default="normal", pattern=r"^(low|normal|high|urgent)$")


def home_domain(service: QueryService, key: str, scope="read"):
    domain = service.domain(key, scope)
    if "inventory" not in adapter(domain.adapter).capabilities():
        raise ValueError("This domain adapter does not provide home operations")
    return domain


def inventory(service, key, room=None, limit=50, offset=0):
    domain = home_domain(service, key)
    if not 1 <= limit <= 100 or not 0 <= offset <= 1000:
        raise ValueError("Invalid pagination")
    permitted = service.authorized_sources(domain)
    with connection(domain.dsn()) as conn:
        rooms = conn.execute("SELECT id,slug,display_name FROM core.rooms ORDER BY slug").fetchall()
        assets = conn.execute(
            "SELECT a.id,a.room_id,a.name,a.category,a.manufacturer,a.model,a.warranty_until,"
            "a.verification_status FROM core.assets a JOIN core.rooms r ON r.id=a.room_id "
            "WHERE (%s::text IS NULL OR r.slug=%s) ORDER BY a.name,a.id LIMIT %s OFFSET %s",
            (room, room, limit, offset),
        ).fetchall()
        finishes = conn.execute(
            "SELECT f.* FROM core.finishes f JOIN core.rooms r ON r.id=f.room_id "
            "WHERE (%s::text IS NULL OR r.slug=%s) ORDER BY f.id LIMIT %s OFFSET %s",
            (room, room, limit, offset),
        ).fetchall()
        facts = conn.execute(
            AUTHORIZED_FACTS + "SELECT f.* FROM authorized_facts f WHERE entity_id=ANY(%s::uuid[])",
            (*service.verified_arrays(permitted), [a["id"] for a in assets]),
        ).fetchall()
    return {"rooms": rooms, "assets": assets, "finishes": finishes, "facts": facts}


def maintenance(service, key, room=None, limit=50, offset=0):
    domain = home_domain(service, key)
    if not 1 <= limit <= 100 or not 0 <= offset <= 1000:
        raise ValueError("Invalid pagination")
    with connection(domain.dsn()) as conn:
        return conn.execute(
            "SELECT m.* FROM core.maintenance m JOIN core.rooms r ON r.id=m.room_id "
            "WHERE (%s::text IS NULL OR r.slug=%s) ORDER BY m.created_at DESC,m.id "
            "LIMIT %s OFFSET %s",
            (room, room, limit, offset),
        ).fetchall()


def search_entities(service, key, query, limit=20, offset=0):
    domain = home_domain(service, key)
    if not query.strip() or len(query) > 2000 or not 1 <= limit <= 100 or not 0 <= offset <= 1000:
        raise ValueError("Invalid entity query or pagination")
    permitted = service.authorized_sources(domain)
    with connection(domain.dsn()) as conn:
        rows = conn.execute(
            AUTHORIZED_FACTS
            + """, entities AS (
              SELECT a.id,'asset' AS kind,a.name,r.slug AS room,a.verification_status,
                concat_ws(' ',a.name,a.category,a.manufacturer,a.model,
                  (SELECT string_agg(f.value #>> '{}',' ') FROM authorized_facts f WHERE f.entity_id=a.id)) AS text
              FROM core.assets a JOIN core.rooms r ON r.id=a.room_id
              UNION ALL
              SELECT f.id,'finish',f.location,r.slug,f.verification_status,
                concat_ws(' ',f.location,f.material_type,f.brand,f.product_reference,f.care_instructions)
              FROM core.finishes f JOIN core.rooms r ON r.id=f.room_id
            ) SELECT id,kind,name,room,verification_status,
                ts_rank_cd(to_tsvector('portuguese',text),websearch_to_tsquery('portuguese',%s)) AS score
              FROM entities WHERE to_tsvector('portuguese',text) @@ websearch_to_tsquery('portuguese',%s)
              ORDER BY score DESC,id LIMIT %s OFFSET %s
        """,
            (*service.verified_arrays(permitted), query, query, limit, offset),
        ).fetchall()
        for row in rows:
            row["facts"] = (
                conn.execute(
                    AUTHORIZED_FACTS
                    + "SELECT predicate,value,state FROM authorized_facts WHERE entity_id=%s ORDER BY predicate",
                    (*service.verified_arrays(permitted), row["id"]),
                ).fetchall()
                if row["kind"] == "asset"
                else []
            )
            row["verification"] = "human_inventory_adoption_not_document_verification"
    return rows


def insert_entity(service, key, kind, values):
    from psycopg import sql

    domain = home_domain(service, key, "write")
    tables = {"asset": "assets", "finish": "finishes", "maintenance": "maintenance", "issue": "issues"}
    if kind not in tables:
        raise ValueError("Invalid entity type")
    with connection(domain.dsn()) as conn:
        if kind == "maintenance" and values.get("asset_id"):
            asset = conn.execute(
                "SELECT room_id FROM core.assets WHERE id=%s", (values["asset_id"],)
            ).fetchone()
            if not asset or str(asset["room_id"]) != str(values["room_id"]):
                raise ValueError("Intervention must record the asset's current room")
        row = conn.execute(
            sql.SQL("INSERT INTO core.{} ({}) VALUES ({}) RETURNING *").format(
                sql.Identifier(tables[kind]),
                sql.SQL(",").join(map(sql.Identifier, values)),
                sql.SQL(",").join(sql.Placeholder() for _ in values),
            ),
            list(values.values()),
        ).fetchone()
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES(%s,'create',%s,%s)",
            (service.principal.id, kind, str(row["id"])),
        )
        return row


def move_asset(service, key, asset_id, room_id):
    domain = home_domain(service, key, "write")
    with connection(domain.dsn()) as conn:
        row = conn.execute("SELECT room_id FROM core.assets WHERE id=%s FOR UPDATE", (asset_id,)).fetchone()
        if not row:
            raise ValueError("Unknown asset")
        conn.execute(
            "INSERT INTO core.asset_movements(asset_id,from_room_id,to_room_id,actor) VALUES(%s,%s,%s,%s)",
            (asset_id, row["room_id"], room_id, service.principal.id),
        )
        conn.execute("UPDATE core.assets SET room_id=%s,updated_at=now() WHERE id=%s", (room_id, asset_id))
    return {"id": asset_id, "room_id": room_id}


def link_document(service, key, document_id, kind, entity_id):
    from psycopg import sql

    domain = home_domain(service, key, "write")
    permitted = service.authorized_sources(domain, document_id)
    if not permitted:
        raise Denied("Source not authorized")
    tables = {
        "asset": ("asset_links", "asset_id"),
        "finish": ("finish_links", "finish_id"),
        "room": ("room_links", "room_id"),
        "issue": ("issue_links", "issue_id"),
    }
    if kind not in tables:
        raise ValueError("Unknown link type")
    table, field = tables[kind]
    with connection(domain.dsn()) as conn:
        conn.execute(
            sql.SQL("INSERT INTO documents.{}(source_id,{}) VALUES(%s,%s) ON CONFLICT DO NOTHING").format(
                sql.Identifier(table), sql.Identifier(field)
            ),
            (permitted[0], entity_id),
        )
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES(%s,'link',%s,%s)",
            (service.principal.id, kind, str(entity_id)),
        )
    return {"linked": True}


def review(service, key, proposal_id, decision, asset_id=None, resolve_conflict=False):
    domain = home_domain(service, key, "review")
    if decision not in {"confirm", "reject"}:
        raise ValueError("Invalid decision")
    permitted = service.authorized_sources(domain)
    with connection(domain.dsn()) as conn:
        proposal = conn.execute(
            "SELECT p.* FROM ingestion.proposals p JOIN documents.sources s "
            "ON s.id=p.source_id WHERE p.id=%s AND p.source_id=ANY(%s::uuid[]) "
            "AND p.source_fingerprint=s.content_fingerprint AND s.state='active' AND s.index_batch_id IS NULL "
            "AND (s.id::text,s.content_fingerprint,s.metadata_revision) "
            "IN (SELECT * FROM unnest(%s::text[],%s::text[],%s::text[])) FOR UPDATE OF p,s",
            (proposal_id, permitted, *service.verified_arrays(permitted)),
        ).fetchone()
        if not proposal or not proposal["provenance_available"] or proposal["state"] == "outdated":
            raise Denied("Proposal source unavailable or unauthorized")
        state = "rejected"
        if decision == "reject":
            conn.execute("UPDATE core.facts SET state='outdated' WHERE proposal_id=%s", (proposal_id,))
        if decision == "confirm":
            if not asset_id:
                raise ValueError("Choose an existing asset to confirm this fact")
            # Lock entity before checking conflicts, serializing concurrent reviewers.
            if not conn.execute("SELECT id FROM core.assets WHERE id=%s FOR UPDATE", (asset_id,)).fetchone():
                raise ValueError("Unknown asset")
            data = proposal["proposed_data"]
            previous = conn.execute(
                "SELECT * FROM core.facts WHERE entity_id=%s AND predicate=%s FOR UPDATE",
                (asset_id, data["predicate"]),
            ).fetchone()
            state = "confirmed"
            if previous and previous["value"] != data["value"] and not resolve_conflict:
                state = "conflict"
                conn.execute("UPDATE core.facts SET state='conflict' WHERE id=%s", (previous["id"],))
            else:
                conn.execute(
                    "INSERT INTO core.facts(entity_id,predicate,value,proposal_id,state) "
                    "VALUES(%s,%s,%s,%s,'confirmed') ON CONFLICT(entity_id,predicate) DO UPDATE SET "
                    "value=excluded.value,proposal_id=excluded.proposal_id,state='confirmed'",
                    (asset_id, data["predicate"], Jsonb(data["value"]), proposal_id),
                )
                conn.execute(
                    "INSERT INTO documents.asset_links(source_id,asset_id) VALUES(%s,%s) "
                    "ON CONFLICT DO NOTHING",
                    (proposal["source_id"], asset_id),
                )
        conn.execute(
            "UPDATE ingestion.proposals SET state=%s,decided_at=now(),decided_by=%s WHERE id=%s",
            (state, service.principal.id, proposal_id),
        )
        conn.execute(
            "INSERT INTO audit.events(actor,action,entity_type,entity_id) VALUES(%s,%s,'proposal',%s)",
            (service.principal.id, state, str(proposal_id)),
        )
    return {"state": state}
