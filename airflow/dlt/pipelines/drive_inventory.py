"""Load Drive inventory into PostgreSQL using the dlt runtime selected by Airflow."""

import json
import logging
import sys
from pathlib import Path

from sources.pdkp_drive import DriveAPI, drive_inventory


def load_drive_inventory(*, folder_id: str, oauth: dict, credentials: dict, state_dir: str):
    import dlt

    state_path = Path(state_dir)
    if not state_path.is_absolute() or not state_path.is_dir():
        raise ValueError("An absolute provisioned dlt state directory is required")
    api = DriveAPI(**oauth)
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


if __name__ == "__main__":
    logging.getLogger("dlt").setLevel(logging.CRITICAL)
    try:
        result = load_drive_inventory(**json.load(sys.stdin))
    except Exception as error:
        print(f"Drive inventory failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps({"load_ids": result.loads_ids}))
