"""Load a scoped Paperless observation into the registered domain database."""

import json
import logging
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from sources.pdkp_paperless_inventory import PaperlessReader, digest, paperless_inventory, source_scope


def load_paperless_inventory(*, policy: dict, paperless: dict, credentials: dict, state_dir: str, registered_ids=(),
                             webhook_cutoff: datetime | None = None):
    import dlt

    scope = source_scope(policy)
    path = Path(state_dir)
    if not path.is_absolute() or not path.is_dir() or credentials.get("database") != scope.database:
        raise ValueError("Paperless inventory requires the domain's provisioned destination and state")
    pipeline = dlt.pipeline(pipeline_name=f"pdkp_paperless_{scope.domain_id}",
                            destination=dlt.destinations.postgres(credentials=credentials),
                            dataset_name="pdkp_raw", pipelines_dir=state_dir, restore_from_destination=True)
    source_binding = digest([scope.domain_id, scope.database, paperless["base"].rstrip("/")])
    source = paperless_inventory(scope, lambda: PaperlessReader(**paperless), source_binding, registered_ids,
                                 webhook_cutoff=webhook_cutoff)
    result = pipeline.run(source)
    result.raise_on_failed_jobs()
    return result


def load_registered_inventory(*, policy, paperless, credentials, state_dir, control_database, control_database_name):
    from pdkp_knowledge.index_activation import catalog, connect

    scope = source_scope(policy)
    if control_database_name == scope.database:
        raise ValueError("The catalogue and the domain database must be separate")
    with closing(connect(control_database, control_database_name)) as control, control, control.cursor() as cursor:
        catalog(cursor, scope)
        cursor.execute("SELECT paperless_id FROM public.document_routes WHERE domain_id=%s AND state <> 'revoked'",
                       (scope.domain_id,))
        registered = {row["paperless_id"] for row in cursor.fetchall()}
        cursor.execute("SELECT clock_timestamp() AS watermark")
        webhook_cutoff = cursor.fetchone()["watermark"]
    with closing(connect(credentials, scope.database)) as domain, domain, domain.cursor() as cursor:
        cursor.execute("SELECT paperless_id FROM documents.sources WHERE state <> 'revoked'")
        registered.update(row["paperless_id"] for row in cursor.fetchall())
    return load_paperless_inventory(policy=policy, paperless=paperless, credentials=credentials,
                                    state_dir=state_dir, registered_ids=registered, webhook_cutoff=webhook_cutoff)


def committed_tables(result):
    allowed = {"paperless_sources", "paperless_scans"}
    return sorted({
        name
        for metrics in result.metrics.values()
        for metric in metrics
        for output in metric.get("outputs", ())
        if output.get("physical_dataset_name") == "pdkp_raw"
        for name in output.get("tables", ())
        if name in allowed
    })


if __name__ == "__main__":
    logging.getLogger("dlt").setLevel(logging.CRITICAL)
    try:
        result = load_registered_inventory(**json.load(sys.stdin))
    except Exception as error:
        print(f"Paperless inventory failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"load_ids": result.loads_ids, "tables": committed_tables(result)}))
