"""Real SQL acceptance checks; no mocks. Requires scripts/lab_migrate.py first."""

import os
from uuid import uuid4

import psycopg
import pytest

from knowledge.auth import Denied, Principal
from knowledge.config import Registry
from knowledge.db import connection, migrate
from knowledge.query import QueryService
from scripts.add_room import register_room
from scripts.lab_env import configure

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("PDKP_LAB_DB") != "yes", reason="Requires disposable lab on 55439"),
]


@pytest.fixture
def registry():
    configure()
    return Registry.load()


def test_migrations_are_idempotent_and_guard_wrong_database(registry):
    domain = registry.domain("home")
    from knowledge.adapters import adapter

    migrate(domain.dsn(True), domain.database, adapter(domain.adapter).migrations())
    with pytest.raises(ValueError):
        migrate(domain.dsn(True), "not_the_configured_database", [])


def test_rooms_views_move_and_history_no_duplicate(registry):
    domain = registry.domain("home")
    suffix = uuid4().hex[:8]
    with connection(domain.dsn(True)) as conn:
        prop = conn.execute(
            "INSERT INTO core.properties(name) VALUES('Synthetic acceptance apartment') RETURNING id"
        ).fetchone()["id"]
        kitchen = register_room(conn, "cozinha_" + suffix, "Cozinha sintética", str(prop))
        living = register_room(conn, "sala_" + suffix, "Sala sintética", str(prop))
        assert register_room(conn, "cozinha_" + suffix, "Cozinha sintética", str(prop)) == kitchen
        other = conn.execute("INSERT INTO core.properties(name) VALUES('Other') RETURNING id").fetchone()[
            "id"
        ]
        with pytest.raises(ValueError):
            register_room(conn, "cozinha_" + suffix, "Wrong", str(other))
        asset = conn.execute(
            "INSERT INTO core.assets(room_id,name,category) VALUES(%s,'Forno','eletrodomestico') RETURNING id",
            (kitchen,),
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO core.maintenance(room_id,asset_id,description) VALUES(%s,%s,'Revisão sintética')",
            (kitchen, asset),
        )
        from psycopg import sql

        assert (
            len(
                conn.execute(
                    sql.SQL("SELECT * FROM {}.equipamentos").format(sql.Identifier("cozinha_" + suffix))
                ).fetchall()
            )
            == 1
        )
        assert (
            len(
                conn.execute(
                    sql.SQL("SELECT * FROM {}.equipamentos").format(sql.Identifier("sala_" + suffix))
                ).fetchall()
            )
            == 0
        )
        conn.execute("UPDATE core.assets SET room_id=%s WHERE id=%s", (living, asset))
        assert (
            len(
                conn.execute(
                    sql.SQL("SELECT * FROM {}.equipamentos").format(sql.Identifier("cozinha_" + suffix))
                ).fetchall()
            )
            == 0
        )
        assert (
            len(
                conn.execute(
                    sql.SQL("SELECT * FROM {}.equipamentos").format(sql.Identifier("sala_" + suffix))
                ).fetchall()
            )
            == 1
        )
        assert (
            conn.execute("SELECT room_id FROM core.maintenance WHERE asset_id=%s", (asset,)).fetchone()[
                "room_id"
            ]
            == kitchen
        )


def test_runtime_cannot_ddl_tamper_audit_or_cross_domain(registry):
    d = registry.domain("home")
    for statement in [
        "CREATE TABLE core.unauthorized(id int)",
        "UPDATE audit.events SET actor='tampered'",
        "DELETE FROM audit.events",
        "DELETE FROM public.knowledge_migrations",
    ]:
        with pytest.raises(psycopg.errors.InsufficientPrivilege), connection(d.dsn()) as conn:
            conn.execute(statement)
    with pytest.raises(psycopg.OperationalError):
        with connection(d.dsn().replace("/home_knowledge", "/sample_knowledge")):
            pass


def test_production_pif_grant_plan_targets_exist_after_actual_migrations(registry):
    import re
    import subprocess
    import sys

    from scripts.lab_env import ROOT

    plan = subprocess.run(
        [sys.executable, str(ROOT / "scripts/provision_plan.py"), "--stage", "pif-grants"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    targets = re.findall(r"GRANT [A-Z,]+ ON ([a-z_]+\.[a-z_]+) TO", plan)
    assert targets and "public.pif_receipts" in targets
    assert "core.assets" not in targets and "documents.sources" not in targets
    with connection(registry.domain("home").dsn(True)) as conn:
        for target in targets:
            assert conn.execute("SELECT to_regclass(%s) AS target", (target,)).fetchone()["target"]


def test_pgvector_dimension_and_portuguese_fts(registry):
    with connection(registry.domain("home").dsn()) as conn:
        key = "synthetic-" + uuid4().hex
        conn.execute(
            "INSERT INTO search.embedding_models(key,provider,dimension) VALUES(%s,'synthetic-vector-validation',3)",
            (key,),
        )
        source = conn.execute(
            "INSERT INTO documents.sources(paperless_id,title) VALUES(%s,'synthetic constraint check') RETURNING id",
            (int(uuid4().int % 10**12),),
        ).fetchone()["id"]
        chunk = conn.execute(
            "INSERT INTO documents.chunks(source_id,chunk_no,content) VALUES(%s,0,'Manutenção e limpeza de equipamentos da cozinha') RETURNING id",
            (source,),
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO search.chunk_embeddings(chunk_id,model_key,embedding) VALUES(%s,%s,%s::vector)",
            (chunk, key, "[1,0,0]"),
        )
        # The official PIF writer restricts search_path to pg_catalog. The
        # dimension trigger must work under that same policy.
        previous_path = conn.execute("SHOW search_path").fetchone()["search_path"]
        with conn.transaction():
            conn.execute("SET LOCAL search_path=pg_catalog")
            conn.execute(
                "UPDATE search.chunk_embeddings SET embedding=%s::public.vector WHERE chunk_id=%s",
                ("[1,0,0]", chunk),
            )
            with pytest.raises(psycopg.errors.RaiseException), conn.transaction():
                conn.execute(
                    "UPDATE search.chunk_embeddings SET embedding=%s::public.vector WHERE chunk_id=%s",
                    ("[1,0]", chunk),
                )
        conn.execute("SELECT set_config('search_path',%s,true)", (previous_path,))
        with pytest.raises(psycopg.errors.RaiseException), conn.transaction():
            conn.execute(
                "UPDATE search.chunk_embeddings SET embedding=%s::vector WHERE chunk_id=%s", ("[1,0]", chunk)
            )
        assert conn.execute(
            "SELECT content FROM documents.chunks WHERE id=%s AND search_text @@ plainto_tsquery('portuguese','equipamento cozinha')",
            (chunk,),
        ).fetchone()
        assert (
            conn.execute(
                "SELECT embedding <=> '[1,0,0]'::vector AS distance FROM search.chunk_embeddings WHERE chunk_id=%s",
                (chunk,),
            ).fetchone()["distance"]
            == 0
        )
        # Constraint fixtures are not source documents and must never be active/searchable.
        assert (
            conn.execute("SELECT state FROM documents.sources WHERE id=%s", (source,)).fetchone()["state"]
            == "pending"
        )
        conn.execute("DELETE FROM documents.sources WHERE id=%s", (source,))


def test_catalog_revision_blocks_stale_service_and_disabled_inventory(registry):
    service = QueryService(
        registry,
        Principal(
            "synthetic-policy-test", frozenset({"home"}), frozenset({"read"}), "PAPERLESS_READER_TOKEN"
        ),
    )
    revision = registry.domain("home").route_revision
    assert service.domain("home").id == "home"
    try:
        with connection(os.environ["CONTROL_MIGRATION_URL"]) as conn:
            conn.execute("UPDATE domains SET route_revision=%s WHERE id=%s", (revision + 1, "home"))
        assert "home" not in [d["id"] for d in service.domains()]
        with pytest.raises(Denied):
            service.domain("home")
        with connection(os.environ["CONTROL_MIGRATION_URL"]) as conn:
            conn.execute("UPDATE domains SET route_revision=%s,enabled=false WHERE id=%s", (revision, "home"))
        with pytest.raises(Denied):
            service.domain("home")
    finally:
        with connection(os.environ["CONTROL_MIGRATION_URL"]) as conn:
            conn.execute("UPDATE domains SET route_revision=%s,enabled=true WHERE id=%s", (revision, "home"))


def test_document_derived_inventory_facts_require_live_source_permission(registry):
    import json

    from psycopg import sql
    from psycopg.types.json import Jsonb

    from knowledge.home import inventory, search_entities
    from scripts.lab_env import ROOT

    os.environ.update(json.loads((ROOT / "local/paperless.lab.json").read_text()))
    fixtures = json.loads((ROOT / "local/paperless-fixtures.json").read_text())
    domain = registry.domain("home")
    suffix = uuid4().hex[:10]
    schema = "acl_" + suffix
    marker = "FONTEACL" + suffix
    with connection(domain.dsn(True)) as conn:
        source = conn.execute(
            "SELECT * FROM documents.sources WHERE paperless_id=%s AND state='active'",
            (fixtures["documents"]["home"],),
        ).fetchone()
        assert source
        prop = conn.execute(
            "INSERT INTO core.properties(name) VALUES('Synthetic ACL regression') RETURNING id"
        ).fetchone()["id"]
        room = register_room(conn, schema, "Synthetic ACL room", str(prop))
        asset = conn.execute(
            "INSERT INTO core.assets(room_id,name,category) VALUES(%s,'Source controlled fixture','synthetic') RETURNING id",
            (room,),
        ).fetchone()["id"]
        proposal = conn.execute(
            "INSERT INTO ingestion.proposals(source_id,entity_kind,proposed_data,state,source_fingerprint) VALUES(%s,'asset_fact',%s,'confirmed',%s) RETURNING id",
            (source["id"], Jsonb({"predicate": "test", "value": marker}), source["content_fingerprint"]),
        ).fetchone()["id"]
        conn.execute(
            "INSERT INTO core.facts(entity_id,predicate,value,proposal_id,state) VALUES(%s,'test',%s,%s,'confirmed')",
            (asset, Jsonb(marker), proposal),
        )

    def service(token):
        return QueryService(
            registry, Principal("synthetic-fact-acl", frozenset({"home"}), frozenset({"read"}), token)
        )

    try:
        allowed = service("PAPERLESS_READER_TOKEN")
        denied = service("PAPERLESS_OUTSIDER_TOKEN")
        assert any(row["entity_id"] == asset for row in inventory(allowed, "home", room=schema)["facts"])
        assert not inventory(denied, "home", room=schema)["facts"]
        assert asset in {row["id"] for row in search_entities(allowed, "home", marker)}
        assert asset not in {row["id"] for row in search_entities(denied, "home", marker)}
    finally:
        with connection(domain.dsn(True)) as conn:
            conn.execute("DELETE FROM core.facts WHERE entity_id=%s", (asset,))
            conn.execute("DELETE FROM ingestion.proposals WHERE id=%s", (proposal,))
            conn.execute("DELETE FROM core.assets WHERE id=%s", (asset,))
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            conn.execute("DELETE FROM core.rooms WHERE id=%s", (room,))
            conn.execute("DELETE FROM core.properties WHERE id=%s", (prop,))
