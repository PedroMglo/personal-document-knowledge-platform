"""Load a scoped Paperless observation into the registered domain database."""

import json
import logging
import sys
from pathlib import Path

from sources.pdkp_paperless_inventory import PaperlessReader, digest, paperless_inventory, source_scope


def load_paperless_inventory(*, policy: dict, paperless: dict, credentials: dict, state_dir: str):
    import dlt

    scope = source_scope(policy)
    path = Path(state_dir)
    if not path.is_absolute() or not path.is_dir() or credentials.get("database") != scope.database:
        raise ValueError("Paperless inventory requires the domain's provisioned destination and state")
    pipeline = dlt.pipeline(pipeline_name=f"pdkp_paperless_{scope.domain_id}",
                            destination=dlt.destinations.postgres(credentials=credentials),
                            dataset_name="pdkp_raw", pipelines_dir=state_dir, restore_from_destination=True)
    source_binding = digest([scope.domain_id, scope.database, paperless["base"].rstrip("/")])
    source = paperless_inventory(scope, lambda: PaperlessReader(**paperless), source_binding)
    result = pipeline.run(source)
    result.raise_on_failed_jobs()
    return result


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
        result = load_paperless_inventory(**json.load(sys.stdin))
    except Exception as error:
        print(f"Paperless inventory failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"load_ids": result.loads_ids, "tables": committed_tables(result)}))
