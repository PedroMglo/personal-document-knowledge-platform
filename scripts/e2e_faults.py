"""Real HTTP/SQL/PIF failures using the synthetic generic domain only.

No existing service is stopped. Dedicated query processes point at deliberately
unavailable loopback endpoints; no fake inference is counted as model execution.
"""

import copy
import json
import os
import socket
import subprocess
import sys
import time

import httpx
import psycopg
import yaml
from pif_sdk import PIFClient, PIFError

from knowledge.config import Registry
from scripts.e2e_generic_clients import DIRECTORY
from scripts.e2e_generic_prepare import STATE
from scripts.e2e_generic_run import counts
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    domain = Registry.model_validate(state["registry"]).domain(state["domain"]["id"])
    before = counts(domain)
    runtime = json.loads((DIRECTORY / "api.runtime.json").read_text())
    credentials = json.loads((DIRECTORY / "credentials.private.json").read_text())
    registry = yaml.safe_load((DIRECTORY / "domains.yaml").read_text())
    registry["domains"] = [row for row in registry["domains"] if row["id"] == domain.id]
    root = ROOT / "local/e2e_real/faults"
    root.mkdir(mode=0o700, exist_ok=True)
    headers = {"Authorization": "Bearer " + credentials["generic-reader"]}
    results = {}
    for scenario in ["llm_unavailable", "embedding_unavailable", "postgres_unavailable"]:
        config = copy.deepcopy(registry)
        environment = {
            key: value for key, value in os.environ.items() if key in {"PATH", "PYTHONPATH", "LANG"}
        }
        environment.update(runtime)
        environment["KNOWLEDGE_MODEL_PATH"] = str(ROOT / "local/models/potion")
        environment["KNOWLEDGE_IDENTITIES_FILE"] = str(DIRECTORY / "identities.json")
        endpoint = "http://127.0.0.1:" + str(unused_port())
        if scenario == "llm_unavailable":
            config["domains"][0]["answer_model"]["endpoint_env"] = "PDKP_FAULT_ENDPOINT"
            environment["PDKP_FAULT_ENDPOINT"] = endpoint
        elif scenario == "embedding_unavailable":
            config["domains"][0]["embedding"]["endpoint_env"] = "PDKP_FAULT_ENDPOINT"
            environment["PDKP_FAULT_ENDPOINT"] = endpoint
        else:
            params = psycopg.conninfo.conninfo_to_dict(environment[domain.dsn_env])
            params.update(host="127.0.0.1", port=str(unused_port()), connect_timeout="2")
            environment[domain.dsn_env] = psycopg.conninfo.make_conninfo(**params)
        path = root / (scenario + ".yaml")
        path.write_text(yaml.safe_dump(config))
        path.chmod(0o600)
        environment["KNOWLEDGE_CONFIG"] = str(path)
        port = unused_port()
        with (root / (scenario + ".private.log")).open("wb") as log:
            process = subprocess.Popen(
                [sys.executable, "-m", "knowledge.cli", "serve", "--port", str(port)],
                env=environment,
                stdout=log,
                stderr=log,
            )
            try:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=90) as client:
                    deadline = time.monotonic() + 20
                    while True:
                        try:
                            if client.get("/healthz").status_code == 200:
                                break
                        except httpx.HTTPError:
                            pass
                        if time.monotonic() > deadline or process.poll() is not None:
                            raise RuntimeError("Fault fixture API startup failed")
                        time.sleep(0.1)
                    base = f"/v1/domains/{domain.id}"
                    if scenario != "postgres_unavailable":
                        lexical = client.post(
                            base + "/search", json={"query": "telescópio", "mode": "lexical"}, headers=headers
                        )
                        assert lexical.status_code == 200 and lexical.json()
                    route, body = (
                        ("/answer", {"question": "Que características do telescópio estão documentadas?"})
                        if scenario == "llm_unavailable"
                        else (
                            "/search",
                            {
                                "query": "telescópio",
                                "mode": "semantic" if scenario == "embedding_unavailable" else "lexical",
                            },
                        )
                    )
                    response = client.post(base + route, json=body, headers=headers)
                    assert response.status_code == 503
                    assert not any(secret in response.text for secret in runtime.values() if len(secret) > 20)
                    assert "citations" not in response.json()
                    results[scenario] = {"http_status": 503, "no_answer_or_credentials": True}
            finally:
                process.terminate()
                process.wait(timeout=10)
    with PIFClient("http://127.0.0.1:18765", state["pif_token"], state["project"]) as client:
        client.plan(state["pipeline"])
        for name in ["processor_inexistente", "routing_incompativel"]:
            pipeline = copy.deepcopy(state["pipeline"])
            pipeline["pipeline_id"] = "fault-" + name.replace("_", "-")
            if name == "processor_inexistente":
                pipeline["processors"][1]["use"] = "knowledge.nonexistent@99.0.0"
            else:
                pipeline["targets"][0]["record_types"] = ["unknown.unapproved.v999"]
            try:
                client.plan(pipeline)
            except PIFError as exc:
                expected = (
                    "resource_not_found_or_forbidden"
                    if name == "processor_inexistente"
                    else "typed_target_contract_not_allowlisted"
                )
                assert exc.status == 403 and exc.code == expected
                # The private artifact retains the actual validation response.
                save(root / (name + ".private.json"), {"error_type": type(exc).__name__, "error": str(exc)})
                results[name] = {"plan_rejected": True, "error_code": exc.code, "http_status": exc.status}
            else:
                raise RuntimeError("Invalid PIF plan was accepted")
    assert counts(domain) == before
    results["sql_unchanged"] = True
    results["synthetic_domain_only"] = True
    save(ROOT / "local/e2e_real/faults.json", results)
    print(json.dumps(results), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/fault_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "fault_error.private.json",
                }
            )
        )
        raise SystemExit(1)
