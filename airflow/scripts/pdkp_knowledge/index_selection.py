"""Select outstanding work for the exact Paperless scan verified by dbt."""

from contextlib import closing
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from pipelines.paperless_index import index_identity, recipe_sha256
from sources.pdkp_paperless_inventory import source_scope

from .build_routes import LOAD_ID
from .index_activation import catalog, connect
from .paperless_pages import ObservationChanged, PagePolicy


@dataclass(frozen=True)
class IndexTarget:
    paperless_id: int
    source_uuid: UUID
    reindex_nonce: UUID | None


@dataclass(frozen=True)
class IndexSelection:
    revocations: tuple[int, ...]
    candidates: tuple[IndexTarget, ...]


def select_work(*, policy: dict, database: dict, control_database: dict, control_database_name: str,
                page_policy: dict, load_ids: list[str]) -> IndexSelection:
    scope = source_scope(policy)
    if control_database_name == scope.database or not isinstance(load_ids, list) or not load_ids or any(
        not isinstance(value, str) or not LOAD_ID.fullmatch(value) for value in load_ids
    ):
        raise ValueError("An approved catalogue and exact verified inventory loads are required")
    recipe = recipe_sha256(scope, PagePolicy(**page_policy))
    with closing(connect(database, scope.database)) as domain:
        domain.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with domain, domain.cursor() as cursor:
            cursor.execute("""
                SELECT scan_load_id FROM pdkp_models.paperless_current_scan
                WHERE domain_id=%s AND route_revision=%s AND processing_profile=%s AND policy_sha256=%s
            """, (scope.domain_id, scope.route_revision, scope.processing_profile, scope.policy_hash))
            scans = cursor.fetchall()
            if len(scans) != 1 or scans[0]["scan_load_id"] not in load_ids:
                raise ObservationChanged("The verified inventory is no longer current")
            cursor.execute("""
                SELECT route.paperless_id, route.status, route.source_load_id,
                       route.content_fingerprint, route.metadata_revision,
                       source.id::text AS source_id, source.reindex_nonce::text,
                       source.index_batch_id::text, source.state AS source_state,
                       receipt.delivery_key
                FROM pdkp_models.paperless_current_routes AS route
                LEFT JOIN documents.sources AS source ON source.paperless_id=route.paperless_id
                LEFT JOIN ingestion.index_publications AS receipt ON receipt.batch_id=source.index_batch_id
                WHERE route.domain_id=%s AND route.scan_load_id=%s AND route.status IN ('ready','revoked')
                ORDER BY route.paperless_id
            """, (scope.domain_id, scans[0]["scan_load_id"]))
            routes = cursor.fetchall()
    with closing(connect(control_database, control_database_name)) as control:
        control.set_session(readonly=True, isolation_level="REPEATABLE READ")
        with control, control.cursor() as cursor:
            catalog(cursor, scope)
            cursor.execute("""
                SELECT paperless_id, state, index_batch_id::text, fingerprint, metadata_revision
                FROM document_routes WHERE domain_id=%s
            """, (scope.domain_id,))
            publications = {row["paperless_id"]: row for row in cursor.fetchall()}

    revocations = []
    candidates = []
    for route in routes:
        identifier = route["paperless_id"]
        publication = publications.get(identifier, {})
        if route["status"] == "revoked":
            if (route["source_state"] not in (None, "revoked") or publication.get("state") not in (None, "revoked")):
                revocations.append(identifier)
            continue
        source_id = (UUID(route["source_id"]) if route["source_id"] else
                     uuid5(NAMESPACE_URL, f"urn:pdkp:index:{scope.domain_id}:paperless:{identifier}"))
        nonce = UUID(route["reindex_nonce"]) if route["reindex_nonce"] else None
        key = index_identity(scope.domain_id, identifier, route["source_load_id"], scope.policy_hash,
                             source_id, recipe, nonce)
        if (route["delivery_key"] != key or route["source_state"] != "active" or publication.get("state") != "active"
                or publication.get("index_batch_id") != route["index_batch_id"]
                or publication.get("fingerprint") != route["content_fingerprint"]
                or publication.get("metadata_revision") != route["metadata_revision"]):
            candidates.append(IndexTarget(identifier, source_id, nonce))
    return IndexSelection(tuple(revocations), tuple(candidates))
