"""Commit private index candidates and evidence as one native dlt load."""

import json
import logging
import sys
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID, uuid4

import psycopg2
from pdkp_ai.extraction_contracts import extraction_contract
from pdkp_ai.model_policy import CHAT_MODEL, EMBEDDING_DIMENSIONS, EMBEDDING_KEY, EMBEDDING_MODEL, MODELS
from pdkp_ai.private_gateway import PrivateGPU
from pdkp_knowledge.build_routes import LOAD_ID, SSL_OPTIONS
from pdkp_knowledge.enrich_pages import PROMPTS, EnrichedSource, process_source
from pdkp_knowledge.index_progress import IndexProgress
from pdkp_knowledge.paperless_pages import PARSER_VERSION, ObservationChanged, ObservedDocument, PagePolicy
from pdkp_knowledge.verified_scan import current_scan
from psycopg2.extras import RealDictCursor
from sources.pdkp_paperless_inventory import PaperlessReader, SourceScope, digest, source_scope

DATASET = "pdkp_index_raw"
TABLE = "paperless_index_candidates"
RECIPE_VERSION = 1
ROW_COLUMNS = {
    name: {"data_type": kind, "nullable": False}
    for name, kind in {
        "delivery_key": "text", "batch_id": "text", "domain_id": "text", "paperless_id": "bigint",
        "kind": "text", "payload": "json",
    }.items()
}


@dataclass(frozen=True)
class IndexRoute:
    observation: ObservedDocument
    scan_load_id: str
    source_load_id: str


def read_route(cursor, scope: SourceScope, load_ids: list[str], paperless_id: int) -> IndexRoute:
    if not isinstance(load_ids, list) or not load_ids or any(
        not isinstance(value, str) or not LOAD_ID.fullmatch(value) for value in load_ids
    ):
        raise ValueError("A validated inventory load is required")
    cursor.execute("""
        SELECT scan_id, scan_load_id, source_load_id, policy_sha256, domain_id, paperless_id,
               paperless_version_id, status, route_revision, processing_profile,
               content_fingerprint, metadata_revision
        FROM pdkp_models.paperless_current_routes
        WHERE domain_id = %s AND paperless_id = %s AND scan_load_id = ANY(%s)
          AND policy_sha256 = %s AND route_revision = %s AND status = 'ready'
    """, (scope.domain_id, paperless_id, load_ids, scope.policy_hash, scope.route_revision))
    rows = cursor.fetchall()
    if len(rows) != 1:
        current_scan(cursor, scope, load_ids)
        raise ObservationChanged("The source is no longer ready in the validated inventory")
    row = rows[0]
    scan_load_id, source_load_id = row.pop("scan_load_id"), row.pop("source_load_id")
    row["scan_id"] = UUID(row["scan_id"])
    return IndexRoute(ObservedDocument(**row), scan_load_id, source_load_id)


def current_route(conn, scope, load_ids, paperless_id):
    with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        return read_route(cursor, scope, load_ids, paperless_id)


def verify_source_unchanged(conn, scope, original):
    with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        scan = current_scan(cursor, scope)
        latest = read_route(cursor, scope, [scan["scan_load_id"]], original.observation.paperless_id)
    observation = replace(latest.observation, scan_id=original.observation.scan_id)
    if latest.source_load_id != original.source_load_id or observation != original.observation:
        raise ObservationChanged("The source revision changed during index preparation")


def report_progress(phase, completed, total, reused):
    print(f"PDKP_INDEX_PROGRESS {phase} {completed} {total} {reused}", file=sys.stderr, flush=True)


def recipe_sha256(scope: SourceScope, policy: PagePolicy) -> str:
    parameters = asdict(policy)
    if policy.extraction_pages is not None:
        parameters["extraction_pages"] = sorted(set(policy.extraction_pages))
    schema, _ = extraction_contract(scope.domain_id)
    return digest([RECIPE_VERSION, scope.processing_profile, parameters, PARSER_VERSION, MODELS,
                   EMBEDDING_DIMENSIONS, PROMPTS[scope.domain_id], schema])


def delivery_key(route: IndexRoute, source_id: UUID, recipe: str, reindex_nonce: UUID | None) -> str:
    source = route.observation
    return index_identity(source.domain_id, source.paperless_id, route.source_load_id, source.policy_sha256,
                          source_id, recipe, reindex_nonce)


def index_identity(domain_id: str, paperless_id: int, source_load_id: str, policy_sha256: str,
                   source_id: UUID, recipe: str, reindex_nonce: UUID | None) -> str:
    return digest([domain_id, paperless_id, source_load_id, policy_sha256, str(source_id), recipe,
                   str(reindex_nonce) if reindex_nonce else None])


def rows_for(result: EnrichedSource, route: IndexRoute, key: str, recipe: str, reindex_nonce: UUID | None):
    source = result.source
    observation = source.source
    if observation != route.observation or not result.windows:
        raise ValueError("The index candidate must contain chunks from the verified inventory revision")
    identity = {"delivery_key": key, "batch_id": str(result.execution_id), "domain_id": observation.domain_id,
                "paperless_id": observation.paperless_id}
    yield {**identity, "kind": "delivery", "payload": {
        "scan_id": str(observation.scan_id), "scan_load_id": route.scan_load_id,
        "source_load_id": route.source_load_id, "source_uuid": str(source.source_uuid),
        "paperless_version_id": observation.paperless_version_id, "route_revision": observation.route_revision,
        "processing_profile": observation.processing_profile, "policy_sha256": observation.policy_sha256,
        "content_fingerprint": observation.content_fingerprint, "metadata_revision": observation.metadata_revision,
        "recipe_sha256": recipe, "pdf_variant": source.pdf_variant, "pdf_sha256": source.pdf_sha256,
        "reindex_nonce": str(reindex_nonce) if reindex_nonce else None,
        "page_count": source.page_count, "model_key": EMBEDDING_KEY, "chunk_count": len(result.windows),
        "record_count": len(result.records), "rejected": result.rejected,
        "embedding_model": EMBEDDING_MODEL, "embedding_revision": MODELS[EMBEDDING_MODEL],
        "extraction_model": CHAT_MODEL, "extraction_revision": MODELS[CHAT_MODEL],
    }}
    for indexed in result.windows:
        window = indexed.window
        yield {**identity, "kind": "chunk", "payload": {
            "id": str(window.id), "page": window.physical_page, "chunk_no": window.chunk_no, "offset": window.offset,
            "text": window.text, "content_sha256": window.content_sha256, "page_revision": window.page_revision,
            "extract": window.extract, "embedding": indexed.embedding, "gpu": asdict(indexed.gpu),
        }}
    for record in result.records:
        yield {**identity, "kind": "record", "payload": {
            "window_id": str(record.window_id), "page_revision": record.page_revision,
            "documentary": record.data, "gpu": asdict(record.gpu),
        }}


def committed_receipt(conn, key: str):
    with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        cursor.execute("SELECT to_regclass('pdkp_index_raw.paperless_index_candidates') AS relation")
        if cursor.fetchone()["relation"] is None:
            return None
        cursor.execute("""
            SELECT c.batch_id, c.delivery_key, c._dlt_load_id AS load_id
            FROM pdkp_index_raw.paperless_index_candidates AS c
            JOIN pdkp_index_raw._dlt_loads AS load ON load.load_id = c._dlt_load_id AND load.status = 0
            WHERE c.delivery_key = %s AND c.kind = 'delivery'
            ORDER BY load.inserted_at, c.batch_id LIMIT 1
        """, (key,))
        row = cursor.fetchone()
        return dict(row) if row else None


def stage_document(
    *, policy: dict, paperless: dict, database: dict, state_dir: str, pdf_python: str,
    page_policy: dict, gpu_socket: str, gpu_relay_uid: int, load_ids: list[str], paperless_id: int,
    source_uuid: str, reindex_nonce: str | None = None,
) -> dict:
    import dlt

    scope = source_scope(policy)
    directory = Path(state_dir)
    tls = database["query"]
    if (scope.database != database["database"] or tls.get("sslmode") != "verify-full"
            or not set(tls) <= SSL_OPTIONS or not directory.is_absolute() or not directory.is_dir()
            or type(paperless_id) is not int or paperless_id < 1):
        raise ValueError("The domain's approved PostgreSQL connection and state path are required")
    page_rules = PagePolicy(**page_policy)
    source_id = UUID(source_uuid)
    nonce = UUID(reindex_nonce) if reindex_nonce else None
    with closing(psycopg2.connect(
        host=database["host"], port=database["port"], dbname=scope.database,
        user=database["username"], password=database["password"], **tls,
    )) as conn:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(810542, 1)")
            if not cursor.fetchone()[0]:
                raise RuntimeError("The domain index writer is already active")
        route = current_route(conn, scope, load_ids, paperless_id)
        recipe = recipe_sha256(scope, page_rules)
        key = delivery_key(route, source_id, recipe, nonce)
        if receipt := committed_receipt(conn, key):
            return {**receipt, "existing": True}
        pipeline = dlt.pipeline(pipeline_name=f"pdkp_index_{scope.domain_id}", pipelines_dir=state_dir,
                                destination=dlt.destinations.postgres(credentials=database),
                                dataset_name=DATASET, restore_from_destination=True)
        if pipeline.has_pending_data:
            pipeline.run().raise_on_failed_jobs()
            if receipt := committed_receipt(conn, key):
                return {**receipt, "existing": True}
        with TemporaryDirectory(dir=directory) as scratch, closing(PaperlessReader(**paperless)) as reader:
            result = process_source(
                reader, scope, route.observation, source_uuid=source_id, execution_id=uuid4(), page_policy=page_rules,
                scratch=Path(scratch), pdf_python=Path(pdf_python), gpu=PrivateGPU(Path(gpu_socket), relay_uid=gpu_relay_uid),
                progress=IndexProgress(directory / "inference" / key), report=report_progress,
            )
        verify_source_unchanged(conn, scope, route)
        resource = dlt.resource(rows_for(result, route, key, recipe, nonce), name=TABLE, write_disposition="append",
                                columns=ROW_COLUMNS)
        pipeline.run(resource).raise_on_failed_jobs()
        if not (receipt := committed_receipt(conn, key)):
            raise RuntimeError("dlt did not commit the requested index candidate")
        return {**receipt, "existing": False}


if __name__ == "__main__":
    logging.getLogger("dlt").setLevel(logging.CRITICAL)
    try:
        output = stage_document(**json.load(sys.stdin))
    except Exception as error:
        print(f"Paperless index staging failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(output))
