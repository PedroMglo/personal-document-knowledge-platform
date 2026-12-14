"""Load Drive inventory into PostgreSQL using the dlt runtime selected by Airflow."""

import json
import logging
import sys
from pathlib import Path

from sources.pdkp_drive import DriveAPI, drive_inventory


def load_drive_inventory(*, folder_id: str, oauth: dict, credentials: dict, state_dir: str, proxies=None):
    import dlt

    state_path = Path(state_dir)
    if not state_path.is_absolute() or not state_path.is_dir():
        raise ValueError("An absolute provisioned dlt state directory is required")
    api = DriveAPI(**oauth, proxies=proxies)
    pipeline = dlt.pipeline(
        pipeline_name="pdkp_drive_inventory",
        destination=dlt.destinations.postgres(credentials=credentials),
        dataset_name="pdkp_raw",
        pipelines_dir=state_dir,
        restore_from_destination=True,
    )
    result = pipeline.run(drive_inventory(api.get, folder_id))
    result.raise_on_failed_jobs()
    return result


def inventory_loaded(result):
    return any(
        output.get("physical_dataset_name") == "pdkp_raw" and "drive_inventory" in output.get("tables", ())
        for metrics in result.metrics.values()
        for metric in metrics
        for output in metric.get("outputs", ())
    )


if __name__ == "__main__":
    logging.getLogger("dlt").setLevel(logging.CRITICAL)
    try:
        result = load_drive_inventory(**json.load(sys.stdin))
    except Exception as error:
        print(f"Drive inventory failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"load_ids": result.loads_ids, "inventory_loaded": inventory_loaded(result)}))
