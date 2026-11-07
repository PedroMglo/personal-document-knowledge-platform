#!/usr/bin/env python3
"""Create a named room and read-only room-scoped PostgreSQL views.

Run using an owner/migration role on the home_knowledge DB only.
Requires: psycopg[binary] (psycopg 3)
Example:
  HOME_DATABASE_URL='postgresql://.../home_knowledge' \
    python scripts/add_room.py cozinha 'Cozinha' PROPERTY_UUID
"""

import argparse
import os
import re
import sys

from psycopg import connect, sql
from psycopg.rows import tuple_row


def register_room(conn, slug: str, name: str, property_id: str):
    if not re.fullmatch(r"[a-z][a-z0-9_]{1,48}", slug):
        raise ValueError("Room slug must be lowercase ASCII, max 49 characters")
    # Prevent confusion with service schemas / future expansion.
    if slug.startswith("pg_") or slug in {
        "core",
        "documents",
        "search",
        "ingestion",
        "audit",
        "public",
        "paperless",
        "information_schema",
    }:
        raise ValueError("This schema name is reserved")

    with conn.transaction():
        with conn.cursor(row_factory=tuple_row) as cur:
            cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (slug,))
            cur.execute(
                "SELECT id, schema_name, property_id FROM core.rooms WHERE slug=%s FOR UPDATE", (slug,)
            )
            found = cur.fetchone()
            if found:
                room_id, existing_schema, existing_property = found
                if str(existing_property) != str(property_id):
                    raise ValueError("Room belongs to another property")
                if existing_schema != slug:
                    raise ValueError("Existing room schema differs; migration required")
                cur.execute("UPDATE core.rooms SET display_name=%s WHERE id=%s", (name, room_id))
            else:
                cur.execute("SELECT 1 FROM pg_namespace WHERE nspname=%s", (slug,))
                if cur.fetchone():
                    raise ValueError("Schema already exists outside the room registry")
                cur.execute(
                    "INSERT INTO core.rooms (property_id,slug,display_name,schema_name) "
                    "VALUES (%s,%s,%s,%s) RETURNING id",
                    (property_id, slug, name, slug),
                )
                room_id = cur.fetchone()[0]
            cur.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(sql.Identifier(slug)))
            # Every view has a fixed room ID; the data stays normalized in core.
            # Only the migration/owner role creates these objects.
            definitions = {
                "equipamentos": "SELECT id, room_id, name AS nome, category AS categoria, "
                "manufacturer AS marca, model AS modelo, acquired_on AS comprado_em, "
                "warranty_until AS garantia_ate, verification_status AS verificacao "
                "FROM core.assets WHERE room_id = %s::uuid",
                "materiais": "SELECT id, room_id, location AS localizacao, material_type AS material, "
                "brand AS marca, product_reference AS referencia, color_reference AS cor, "
                "care_instructions AS manutencao, verification_status AS verificacao "
                "FROM core.finishes WHERE room_id = %s::uuid",
                "ocorrencias": "SELECT id, room_id, title AS titulo, description AS descricao, "
                "priority AS prioridade, state AS estado, reported_at AS reportada_em "
                "FROM core.issues WHERE room_id = %s::uuid",
                "manutencoes": "SELECT id, room_id, description AS descricao, "
                "performed_on AS realizada_em, cost_amount AS custo, currency AS moeda "
                "FROM core.maintenance WHERE room_id = %s::uuid",
                "documentos": "SELECT DISTINCT d.id, d.paperless_id, d.title AS titulo, "
                "d.sensitivity AS sensibilidade, d.last_synced_at AS sincronizado_em "
                "FROM documents.sources d WHERE d.state = 'active' AND d.sensitivity = 'technical' AND ("
                "EXISTS (SELECT 1 FROM documents.room_links rl "
                "WHERE rl.source_id = d.id AND rl.room_id = %s::uuid) OR "
                "EXISTS (SELECT 1 FROM documents.asset_links al "
                "JOIN core.assets a ON a.id = al.asset_id "
                "WHERE al.source_id = d.id AND a.room_id = %s::uuid) OR "
                "EXISTS (SELECT 1 FROM documents.finish_links fl "
                "JOIN core.finishes f ON f.id = fl.finish_id "
                "WHERE fl.source_id = d.id AND f.room_id = %s::uuid))",
            }
            for view, query in definitions.items():
                params = [room_id] * (3 if view == "documentos" else 1)
                # Compose SQL literals via psycopg's trusted literal quoting.
                fragments = query.split("%s")
                if len(fragments) != len(params) + 1:
                    raise ValueError("Invalid view definition placeholder count")
                contents = []
                for idx, fragment in enumerate(fragments):
                    contents.append(sql.SQL(fragment))
                    if idx < len(params):
                        contents.append(sql.Literal(str(params[idx])))
                cur.execute(
                    sql.SQL("CREATE OR REPLACE VIEW {}.{} WITH (security_invoker=true) AS ").format(
                        sql.Identifier(slug), sql.Identifier(view)
                    )
                    + sql.Composed(contents)
                )
    print(f"Room {slug} ready (id={room_id})")
    return room_id


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("slug")
    parser.add_argument("name")
    parser.add_argument("property_id", help="UUID from core.properties")
    args = parser.parse_args()
    dsn = os.getenv("HOME_DATABASE_URL")
    if not dsn:
        sys.exit("Set HOME_DATABASE_URL to the home_knowledge connection string")
    with connect(dsn) as conn:
        register_room(conn, args.slug, args.name, args.property_id)


if __name__ == "__main__":
    main()
