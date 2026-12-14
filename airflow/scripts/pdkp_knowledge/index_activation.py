"""Publish a validated documentary index generation under the domain's live ACL."""

import json
import sys
from contextlib import closing
from uuid import UUID

import psycopg2
from pipelines.paperless_index import delivery_key, read_route, recipe_sha256
from psycopg2.extras import RealDictCursor
from sources.pdkp_paperless_inventory import PaperlessReader, source_scope

from .build_routes import DELIVERY_KEY, LOAD_ID, SSL_OPTIONS
from .paperless_pages import ObservationChanged, PagePolicy


def connect(credentials, expected_database):
    tls = credentials["query"]
    if credentials["database"] != expected_database or tls.get("sslmode") != "verify-full" or not set(tls) <= SSL_OPTIONS:
        raise ValueError("An approved PostgreSQL connection with authenticated TLS is required")
    return psycopg2.connect(
        host=credentials["host"], port=credentials["port"], dbname=expected_database,
        user=credentials["username"], password=credentials["password"], cursor_factory=RealDictCursor, **tls,
    )


def catalog(cursor, scope):
    cursor.execute("""
        SELECT configuration FROM domains
        WHERE id=%s AND database_name=%s AND route_revision=%s AND enabled
    """, (scope.domain_id, scope.database, scope.route_revision))
    row = cursor.fetchone()
    if row is None:
        raise ObservationChanged("The domain catalogue is no longer active")
    config = row["configuration"]
    actual = source_scope({
        "domain_id": config["id"], "database": config["database"], "route_revision": config["route_revision"],
        "processing_profile": config["processing_profile"], "sensitivity": config["sensitivity"],
        "allow_restricted": config["allow_restricted"], "route": config["route"],
    })
    if actual.policy_hash != scope.policy_hash:
        raise ObservationChanged("The reviewed routing policy no longer matches the domain catalogue")
    embedding = config["embedding"]
    return f"{embedding['provider']}:{embedding['model']}@{embedding['revision']}:{embedding['dimension']}"


def lock_publication(control):
    with control, control.cursor() as cursor:
        # Share the reconciler's existing control lock through both database commits.
        cursor.execute("SELECT pg_try_advisory_lock(718206) AS acquired")
        if not cursor.fetchone()["acquired"]:
            raise RuntimeError("The knowledge reconciler is already publishing")


def origin(scope, observation, reader):
    return observation.verify(reader.authorized_document(scope, observation.paperless_id, reader.tags()))


def candidate(cursor, scope, receipt, load_ids, paperless_id, recipe):
    route = read_route(cursor, scope, load_ids, paperless_id)
    cursor.execute("""
        SELECT delivery_key, batch_id, candidate_load_id, payload, current_scan_load_id
        FROM pdkp_models.paperless_index_deliveries
        WHERE domain_id=%s AND paperless_id=%s AND delivery_key=%s AND candidate_load_id=%s
          AND current_scan_load_id=ANY(%s) AND payload->>'recipe_sha256'=%s
    """, (scope.domain_id, paperless_id, receipt["delivery_key"], receipt["load_id"], load_ids, recipe))
    row = cursor.fetchone()
    if row is None or row["batch_id"] != receipt["batch_id"] or row["current_scan_load_id"] != route.scan_load_id:
        raise ObservationChanged("The validated index receipt is no longer current")
    return route, row


def source_intent(cursor, paperless_id, row, route, recipe, *, lock=False):
    cursor.execute(
        "SELECT id::text,reindex_nonce::text,index_batch_id::text,state,content_fingerprint,metadata_revision,"
        "route_revision,model_key,indexed_profile FROM documents.sources WHERE paperless_id=%s"
        + (" FOR UPDATE" if lock else ""),
        (paperless_id,),
    )
    existing = cursor.fetchone()
    source_id = row["payload"]["source_uuid"]
    nonce = row["payload"].get("reindex_nonce")
    if (existing and (existing["id"] != source_id or existing["reindex_nonce"] != nonce)
            or not existing and nonce is not None
            or delivery_key(route, UUID(source_id), recipe, UUID(nonce) if nonce else None) != row["delivery_key"]):
        raise ObservationChanged("The source identity or reindex request no longer matches the validated receipt")
    cursor.execute("SELECT batch_id FROM ingestion.index_publications WHERE batch_id=%s", (row["batch_id"],))
    applied = cursor.fetchone() is not None
    payload = row["payload"]
    fields = ("content_fingerprint", "metadata_revision", "route_revision", "model_key")
    if applied and (
        not existing or existing["index_batch_id"] != row["batch_id"] or existing["state"] != "active"
        or existing["indexed_profile"] != payload["processing_profile"]
        or any(existing[field] != payload[field] for field in fields)
    ):
        raise ObservationChanged("The previously applied receipt has been superseded")
    return applied


def mark_pending(control, scope, paperless_id, row, applied):
    payload = row["payload"]
    with control, control.cursor() as cursor:
        if catalog(cursor, scope) != payload["model_key"]:
            raise ObservationChanged("The index embedding model no longer matches the catalogue")
        cursor.execute("""
            SELECT state,index_batch_id::text,fingerprint,metadata_revision
            FROM document_routes WHERE domain_id=%s AND paperless_id=%s
        """, (scope.domain_id, paperless_id))
        previous = cursor.fetchone()
        if (applied and previous and previous["state"] == "active" and previous["index_batch_id"] == row["batch_id"]
                and previous["fingerprint"] == payload["content_fingerprint"]
                and previous["metadata_revision"] == payload["metadata_revision"]):
            return False
        cursor.execute("""
            INSERT INTO document_routes(domain_id,paperless_id,state,fingerprint,metadata_revision,index_batch_id)
            VALUES (%s,%s,'pending',%s,%s,%s)
            ON CONFLICT(domain_id,paperless_id) DO UPDATE SET state='pending', fingerprint=excluded.fingerprint,
                metadata_revision=excluded.metadata_revision, index_batch_id=excluded.index_batch_id, checked_at=now()
        """, (scope.domain_id, paperless_id, payload["content_fingerprint"], payload["metadata_revision"],
              row["batch_id"]))
    return True


def store_generation(cursor, scope, route, row, recipe, document):
    payload, batch, key, load = row["payload"], row["batch_id"], row["delivery_key"], row["candidate_load_id"]
    source_id = payload["source_uuid"]
    binding = (key, batch, load)
    if source_intent(cursor, document.id, row, route, recipe, lock=True):
        return
    cursor.execute("""
        INSERT INTO documents.sources(id,paperless_id,title,sensitivity,state)
        VALUES (%s,%s,%s,%s,'pending') ON CONFLICT(paperless_id) DO NOTHING
    """, (source_id, document.id, document.title, scope.sensitivity))
    source_intent(cursor, document.id, row, recipe=recipe, route=route, lock=True)
    cursor.execute("""
        INSERT INTO search.embedding_models(key,provider,dimension)
        VALUES (%s,'ollama',1024) ON CONFLICT(key) DO NOTHING
    """, (payload["model_key"],))
    cursor.execute("SELECT dimension,provider,active FROM search.embedding_models WHERE key=%s",
                   (payload["model_key"],))
    if cursor.fetchone() != {"dimension": 1024, "provider": "ollama", "active": True}:
        raise ObservationChanged("The domain embedding model is unavailable")
    cursor.execute("""
        INSERT INTO ingestion.index_publications(
            batch_id,delivery_key,candidate_load_id,scan_id,source_id,paperless_version_id,content_fingerprint,
            metadata_revision,route_revision,model_key,processing_profile,chunk_count,record_count
        ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
    """, (batch, key, load, payload["scan_id"], source_id, document.version_id, document.fingerprint,
          document.metadata_revision, scope.route_revision, payload["model_key"], scope.processing_profile,
          payload["chunk_count"], payload["record_count"]))
    cursor.execute("""
        INSERT INTO ingestion.index_chunks(
            batch_id,chunk_id,chunk_no,physical_page,content,content_sha256,page_revision,embedding
        )
        SELECT batch_id::uuid,chunk_id::uuid,chunk_no,physical_page,content,content_sha256,page_revision,
               embedding::text::public.vector
        FROM pdkp_models.paperless_index_chunks
        WHERE delivery_key=%s AND batch_id=%s AND candidate_load_id=%s
    """, binding)
    if cursor.rowcount != payload["chunk_count"]:
        raise ObservationChanged("The validated chunks changed before publication")
    cursor.execute("""
        INSERT INTO ingestion.index_documentary_records(batch_id,chunk_id,record_type,entity_id,documentary)
        SELECT batch_id::uuid,chunk_id::uuid,record_type,
               coalesce(documentary->>'entity_id',documentary->>'id')::uuid,documentary
        FROM pdkp_models.paperless_index_documentary_records
        WHERE delivery_key=%s AND batch_id=%s AND candidate_load_id=%s
    """, binding)
    if cursor.rowcount != payload["record_count"]:
        raise ObservationChanged("The validated documentary records changed before publication")
    cursor.execute("SELECT ingestion.carry_documentary_reviews(%s)", (batch,))
    cursor.execute("""
        UPDATE documents.sources SET state='active',index_batch_id=%s,paperless_version_id=%s,title=%s,
               content_fingerprint=%s,metadata_revision=%s,route_revision=%s,last_synced_at=now(),
               model_key=%s,indexed_profile=%s,sensitivity=%s
        WHERE id=%s
    """, (batch, document.version_id, document.title, document.fingerprint, document.metadata_revision,
          scope.route_revision, payload["model_key"], scope.processing_profile, scope.sensitivity, source_id))
    if cursor.rowcount != 1:
        raise ObservationChanged("The canonical document disappeared during publication")


def mark_active(control, scope, paperless_id, row):
    with control, control.cursor() as cursor:
        if catalog(cursor, scope) != row["payload"]["model_key"]:
            raise ObservationChanged("The domain catalogue changed during publication")
        cursor.execute("""
            UPDATE document_routes SET state='active',checked_at=now()
            WHERE domain_id=%s AND paperless_id=%s AND state='pending' AND index_batch_id=%s
        """, (scope.domain_id, paperless_id, row["batch_id"]))
        if cursor.rowcount != 1:
            raise ObservationChanged("The pending publication was superseded")
        cursor.execute("""
            INSERT INTO audit_events(actor,action,domain_id,reference)
            VALUES ('airflow','index_activated',%s,%s)
        """, (scope.domain_id, row["batch_id"]))


def activate_index(
    *, policy: dict, paperless: dict, database: dict, control_database: dict, control_database_name: str,
    page_policy: dict, load_ids: list[str], paperless_id: int, receipt: dict,
) -> dict:
    if (type(paperless_id) is not int or paperless_id < 1
            or not DELIVERY_KEY.fullmatch(receipt["delivery_key"]) or not LOAD_ID.fullmatch(receipt["load_id"])):
        raise ValueError("A validated source delivery is required")
    scope = source_scope(policy)
    if control_database_name == scope.database:
        raise ValueError("The catalogue and the domain database must be separate")
    recipe = recipe_sha256(scope, PagePolicy(**page_policy))
    with (closing(connect(control_database, control_database_name)) as control,
          closing(connect(database, scope.database)) as domain,
          closing(PaperlessReader(**paperless)) as reader):
        lock_publication(control)
        with domain, domain.cursor() as cursor:
            route, row = candidate(cursor, scope, receipt, load_ids, paperless_id, recipe)
            applied = source_intent(cursor, paperless_id, row, route, recipe)
        document = origin(scope, route.observation, reader)
        if not mark_pending(control, scope, paperless_id, row, applied):
            return {"batch_id": row["batch_id"], "already_active": True}
        with domain, domain.cursor() as cursor:
            cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            latest = candidate(cursor, scope, receipt, load_ids, paperless_id, recipe)
            if latest != (route, row):
                raise ObservationChanged("The validated candidate changed during publication")
            store_generation(cursor, scope, route, row, recipe, document)
        origin(scope, route.observation, reader)
        mark_active(control, scope, paperless_id, row)
        return {"batch_id": row["batch_id"], "already_active": False}


def revoke_index(
    *, policy: dict, paperless: dict, database: dict, control_database: dict, control_database_name: str,
    load_ids: list[str], paperless_id: int,
) -> dict:
    if type(paperless_id) is not int or paperless_id < 1 or not isinstance(load_ids, list) or not load_ids or any(
        not isinstance(value, str) or not LOAD_ID.fullmatch(value) for value in load_ids
    ):
        raise ValueError("A validated inventory revocation is required")
    scope = source_scope(policy)
    if control_database_name == scope.database:
        raise ValueError("The catalogue and the domain database must be separate")
    with (closing(connect(control_database, control_database_name)) as control,
          closing(connect(database, scope.database)) as domain,
          closing(PaperlessReader(**paperless)) as reader):
        lock_publication(control)
        with domain, domain.cursor() as cursor:
            cursor.execute("""
                SELECT 1 FROM pdkp_models.paperless_current_routes
                WHERE domain_id=%s AND paperless_id=%s AND scan_load_id=ANY(%s)
                  AND route_revision=%s AND policy_sha256=%s AND status='revoked'
            """, (scope.domain_id, paperless_id, load_ids, scope.route_revision, scope.policy_hash))
            if cursor.fetchone() is None:
                raise ObservationChanged("The revocation is no longer in the validated inventory")
        if reader.authorized_document(scope, paperless_id, reader.tags()) is not None:
            raise ObservationChanged("Paperless has restored eligibility since the observation")
        with control, control.cursor() as cursor:
            catalog(cursor, scope)
            cursor.execute("""
                UPDATE document_routes SET state='revoked',fingerprint=NULL,metadata_revision=NULL,index_batch_id=NULL,
                       checked_at=now()
                WHERE domain_id=%s AND paperless_id=%s AND state <> 'revoked'
            """, (scope.domain_id, paperless_id))
            if cursor.rowcount:
                cursor.execute("""
                    INSERT INTO audit_events(actor,action,domain_id,reference)
                    VALUES ('airflow','index_revoked',%s,%s)
                """, (scope.domain_id, str(paperless_id)))
        with domain, domain.cursor() as cursor:
            cursor.execute("""
                UPDATE documents.sources SET state='revoked',last_synced_at=now()
                WHERE paperless_id=%s AND state <> 'revoked'
            """, (paperless_id,))
        return {"revoked": True}


if __name__ == "__main__":
    try:
        arguments = json.load(sys.stdin)
        action = {"activate": activate_index, "revoke": revoke_index}[arguments.pop("action", "activate")]
        result = action(**arguments)
    except Exception as error:
        print(f"Paperless index activation failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))
