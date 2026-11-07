"""Actual extraction-disabled control on the SYNTHETIC PIF namespace only."""

import copy
import json
import os
import subprocess
import sys
import time
import tomllib

from pif_sdk import PIFClient

from knowledge.auth import Denied
from knowledge.config import Domain, Registry
from knowledge.pif_delivery import PreparedSource, activate_delivery
from scripts.e2e_pif_prepare import STATE, pif, save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.e2e_pif_run import sql_counts, worker_env
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    private = json.loads(PRIVATE_STATE.read_text())
    os.environ.update(state["environment"])
    os.environ.update(json.loads((ROOT / "local/paperless.lab.json").read_text()))
    domain = Domain.model_validate(state["domain"])
    private_domain = Domain.model_validate(private["domain"])
    assert state["project"] == "knowledge_synthetic_validation"
    assert state["prepared"]["paperless_id"] != private["prepared"]["paperless_id"]
    before = sql_counts(domain, state["prepared"]["source_id"])
    private_before = sql_counts(private_domain, private["prepared"]["source_id"])
    version = tomllib.loads((ROOT / "processors/home_ai/pyproject.toml").read_text())["project"]["version"]
    wheel = ROOT / f"processors/home_ai/dist/pdkp_home_processors-{version}-py3-none-any.whl"
    for name in ["home-prepare", "home-embeddings"]:
        pif(
            "processor",
            "publish",
            str(wheel),
            "--manifest",
            str(ROOT / f"processors/home_ai/dist/{name}.json"),
            "--project",
            state["project"],
        )
        pif("processor", "approve", f"knowledge.{name}@{version}", "--project", state["project"])
        pif("processor", "deploy", f"knowledge.{name}@{version}", "--project", state["project"])
    pipeline = copy.deepcopy(state["pipeline_definition"])
    pipeline["revision"] = 2
    pipeline["processors"] = [pipeline["processors"][0], pipeline["processors"][2]]
    pipeline["processors"][0]["use"] = "knowledge.home-prepare@" + version
    pipeline["processors"][0]["with"]["extraction_page_numbers"] = []
    pipeline["processors"][1]["use"] = "knowledge.home-embeddings@" + version
    with PIFClient("http://127.0.0.1:18765", state["pif_token"], state["project"]) as client:
        client.plan(pipeline)
        client.register(pipeline)
        run = client.submit(
            pipeline_ref=state["pipeline"] + "@2", idempotency_key="negative-ai-disabled-v1", ttl_seconds=3600
        )
        while run["state"] in {"queued", "running", "retrying"}:
            completed = subprocess.run(
                [sys.executable, "-m", "pif.cli", "worker", "--once"],
                env=worker_env(state),
                capture_output=True,
                timeout=420,
            )
            save(
                ROOT / "local/e2e_real/negative_worker.private.json",
                {
                    "returncode": completed.returncode,
                    "stdout": completed.stdout.decode(errors="replace"),
                    "stderr": completed.stderr.decode(errors="replace"),
                },
            )
            run = client.status(run["id"])
            if run["attempt"] > 1:
                raise RuntimeError("Negative control failed; inspect private audit before retrying")
            time.sleep(0.1)
        assert run["state"] == "succeeded"
        after = sql_counts(domain, state["prepared"]["source_id"])
        assert sum(before["typed"].values()) > 0 and sum(after["typed"].values()) == 0
        assert after["chunks"] == after["vectors"] == 1
        assert sql_counts(private_domain, private["prepared"]["source_id"]) == private_before
        events = [row for row in client.request("GET", "/v1/logs") if row["body"].get("run_id") == run["id"]]
        assert not any(row["event"] == "inference_completed" for row in events)
        try:
            activate_delivery(
                Registry.model_validate(state["registry"]),
                domain,
                PreparedSource(**state["prepared"]),
                client=client,
                run_id=run["id"],
                project=state["project"],
                pipeline=state["pipeline"],
                target_ids=state["target_ids"],
                processor_release=state["processor_release"],
                metrics={"model_revision": state["model_revision"]},
            )
        except Denied:
            denied = True
        else:
            denied = False
        assert denied
        result = {
            "synthetic_namespace_only": True,
            "pif_run_id": run["id"],
            "before": before,
            "after": after,
            "llm_calls": 0,
            "private_data_unchanged": True,
            "activation_without_inference_denied": True,
        }
        save(ROOT / "local/e2e_real/negative_ai.private.json", result)
        print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/negative_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "negative_error.private.json",
                }
            )
        )
        raise SystemExit(1)
