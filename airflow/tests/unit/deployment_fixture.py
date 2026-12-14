"""Synthetic administrative bindings for parsing the Airflow test bundle."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]


def approved_project():
    envelopes = []
    for path in sorted((ROOT / "contracts/connections").glob("pdkp_*.yml")):
        request = yaml.safe_load(path.read_text())
        conn = request["connection"]
        role = conn["conn_id"].removeprefix("pdkp_")
        domain = role.split("_", 1)[0]
        if domain == "postgres":
            role = role.removeprefix("postgres_")
            suffix = ""
        elif role.endswith("_index_control"):
            suffix = "_control"
        else:
            suffix = f"_{domain}"
        effective = {**conn, "host": "postgres", "port": 5432, "schema": "pdkp_airflow_conformance" + suffix,
                     "login": f"pdkp_conformance_{role}"}
        envelopes.append({"kind": "connection", "id": conn["conn_id"], "project_id": "pdkp",
                          "request": request, "bindings": {"connection": effective}})
    paperless = ROOT / "contracts/access/pdkp_paperless_api.yml"
    envelopes.append({"kind": "access", "id": paperless.stem, "project_id": "pdkp",
                      "request": yaml.safe_load(paperless.read_text())})
    return {"environment": "conformance", "runtime_id": "pdkp-py312-v1", "resource_envelopes": envelopes}
