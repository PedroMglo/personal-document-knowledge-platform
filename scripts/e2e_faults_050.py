"""Actual HTTP failure/authorization tests against the synthetic PIF0.5 domain.

Each disposable API process receives a deliberately unavailable dependency.
No existing daemon/database/worker is stopped, and no fake response counts as AI.
"""

import copy
import json
import os
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import psycopg
import yaml

from scripts.e2e_pif_prepare import save
from scripts.e2e_source050_restore import table_fingerprints
from scripts.lab_env import ROOT


def unused_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def main():
    os.umask(0o077)
    source = ROOT / "local/e2e_real/source050"
    state = json.loads((source / "state.private.json").read_text())
    runtime_path = source / "app-runtime"
    runtime = json.loads((runtime_path / "api.runtime.json").read_text())
    credentials = json.loads((runtime_path / "credentials.private.json").read_text())
    registry = yaml.safe_load((runtime_path / "domains.yaml").read_text())
    assert len(registry["domains"]) == 1 and registry["domains"][0]["adapter"] == "generic"
    before = table_fingerprints(state["database"])
    directory = ROOT / "local/e2e_real" / ("faults050-" + uuid4().hex[:8])
    directory.mkdir(mode=0o700)
    save(ROOT / "local/e2e_real/faults050.latest.private.json", {"directory": str(directory)})
    results = {}
    base = "/v1/domains/" + state["domain"]["id"]
    headers = {"Authorization": "Bearer " + credentials["model-reader"]}
    for scenario in ["baseline_healthy", "llm_unavailable", "embedding_unavailable", "postgres_unavailable"]:
        config = copy.deepcopy(registry)
        environment = {key: os.environ[key] for key in ["PATH", "LANG", "LC_ALL"] if key in os.environ}
        environment.update(runtime)
        environment["PYTHONPATH"] = str(ROOT / "src")
        environment["KNOWLEDGE_IDENTITIES_FILE"] = str(runtime_path / "identities.json")
        endpoint = "http://127.0.0.1:" + str(unused_port())
        if scenario == "llm_unavailable":
            config["domains"][0]["answer_model"]["endpoint_env"] = "PDKP_TEST_LOCAL_ENDPOINT"
            environment["PDKP_TEST_LOCAL_ENDPOINT"] = endpoint
        elif scenario == "embedding_unavailable":
            config["domains"][0]["embedding"]["endpoint_env"] = "PDKP_TEST_LOCAL_ENDPOINT"
            environment["PDKP_TEST_LOCAL_ENDPOINT"] = endpoint
        elif scenario == "postgres_unavailable":
            key = config["domains"][0]["dsn_env"]
            parameters = psycopg.conninfo.conninfo_to_dict(environment[key])
            parameters.update(host="127.0.0.1", port=str(unused_port()), connect_timeout="2")
            environment[key] = psycopg.conninfo.make_conninfo(**parameters)
        configuration = directory / (scenario + ".private.yaml")
        configuration.write_text(yaml.safe_dump(config))
        configuration.chmod(0o600)
        environment["KNOWLEDGE_CONFIG"] = str(configuration)
        port = unused_port()
        with (directory / (scenario + ".private.log")).open("wb") as log:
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
                        if process.poll() is not None or time.monotonic() > deadline:
                            raise RuntimeError("Disposable API failed readiness")
                        time.sleep(0.2)
                    assert client.get(base + "/facts").status_code == 401
                    assert client.get("/v1/domains/home/facts", headers=headers).status_code == 403
                    if scenario != "postgres_unavailable":
                        response = client.post(
                            base + "/search", headers=headers, json={"query": "telescópio", "mode": "lexical"}
                        )
                        assert response.status_code == 200 and response.json()
                    if scenario in {"baseline_healthy", "llm_unavailable"}:
                        response = client.post(
                            base + "/search",
                            headers=headers,
                            json={"query": "telescópio", "mode": "semantic"},
                        )
                        assert response.status_code == 200 and response.json()
                    if scenario == "baseline_healthy":
                        response = client.post(
                            base + "/answer",
                            headers=headers,
                            json={"question": "Qual é a referência documentada do telescópio?"},
                        )
                        payload = response.json()
                        assert response.status_code == 200 and payload["inference"]["gpu_verified"]
                        assert payload["citations"] and payload["physical_confirmation"] is False
                        results[scenario] = {
                            "http_status": 200,
                            "semantic_search": True,
                            "local_gpu_answer": True,
                            "citations": len(payload["citations"]),
                        }
                        continue
                    if scenario == "llm_unavailable":
                        path, body = "/answer", {"question": "Que referência do telescópio está documentada?"}
                    else:
                        path, body = (
                            "/search",
                            {
                                "query": "telescópio",
                                "mode": "semantic" if scenario == "embedding_unavailable" else "lexical",
                            },
                        )
                    response = client.post(base + path, headers=headers, json=body)
                    assert response.status_code == 503 and "citations" not in response.json()
                    assert not any(value in response.text for value in runtime.values() if len(value) > 20)
                    results[scenario] = {
                        "http_status": 503,
                        "no_answer_or_credentials": True,
                        "anonymous_denied": True,
                        "cross_domain_denied": True,
                    }
            finally:
                process.terminate()
                process.wait(timeout=10)
    assert before == table_fingerprints(state["database"])
    results.update(
        status="PASS",
        source_sql_value_hashes_unchanged=True,
        existing_services_stopped=False,
        synthetic_domain_only=True,
    )
    save(directory / "result.private.json", results)
    print(json.dumps(results), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/faults050-error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
