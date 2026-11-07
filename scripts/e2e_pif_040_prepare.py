"""Explicit consumer configuration for the signed PIF 0.4.0 release.

No automatic framework compatibility layer. Old connection files are retained
in the rollback snapshot; reviewed v1 envelopes are registered by the operator CLI.
"""

import json
import os
import time

from scripts.e2e_generic_prepare import STATE as GENERIC
from scripts.e2e_pif_prepare import STATE as SYNTHETIC
from scripts.e2e_pif_prepare import pif, save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.lab_env import ROOT


def main():
    os.umask(0o077)
    from pif import __version__

    assert __version__ == "0.4.0"
    count = 0

    def replace_refs(value, refs):
        if isinstance(value, dict):
            return {key: replace_refs(item, refs) for key, item in value.items()}
        if isinstance(value, list):
            return [replace_refs(item, refs) for item in value]
        return refs.get(value, value) if isinstance(value, str) else value

    for state_path, directory in [
        (SYNTHETIC, "pif-synthetic-config"),
        (PRIVATE_STATE, "pif-real-config"),
        (GENERIC, "pif-generic-config"),
    ]:
        state = json.loads(state_path.read_text())
        destination = ROOT / "local/e2e_real/pif040-config" / state["project"]
        destination.mkdir(mode=0o700, parents=True, exist_ok=True)
        references = {}
        for path in (ROOT / "local/e2e_real" / directory).glob("*.json"):
            value = json.loads(path.read_text())
            if "driver" not in value:
                continue
            value.update(api_version="pif/connection/v1", kind="connection")
            original_ref = value["ref"]
            value["ref"] = original_ref + "_v040"
            references[original_ref] = value["ref"]
            references[original_ref + ".v040"] = value["ref"]
            target = destination / path.name
            save(target, value)
            print(
                json.dumps({"registering_connection": value["ref"], "project": state["project"]}), flush=True
            )
            pif("connections", "add", str(target), "--project", state["project"])
            count += 1
        save(state_path.with_name(state_path.name + f".{time.time_ns()}.pre040"), state)
        state["pif_core_version"] = "0.4.0"
        state["pif_core_commit"] = "61f26d15462c9cc2fb4e540e1fc14d4c5e7b1a4b"
        key = "pipeline" if state_path == GENERIC else "pipeline_definition"
        state[key] = replace_refs(state[key], references)
        state[key]["revision"] = 4
        if state_path == PRIVATE_STATE:
            # Repeat the actual failed 144x1024 case, not only a provider unit test.
            state[key]["processors"][0]["with"]["chunk_size"] = 1600
        token = (
            state.get("pif040_schema_token")
            or pif(
                "identity",
                "issue",
                "--name",
                "knowledge-consumer-v040",
                "--project",
                state["project"],
                *[
                    item
                    for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"]
                    for item in ["--scope", scope]
                ],
                *[item for reference in sorted(set(references.values())) for item in ["--connection", reference]],
            )["token"]
        )
        state["pif040_schema_token"] = state["pif040_token"] = state["pif_token"] = token
        if "private_pif_token" in state:
            state["private_pif_token"] = token
        save(state_path, state)
    result = {
        "pif_version": "0.4.0",
        "connection_v1_envelopes_registered": count,
        "private_case_chunk_size": 1600,
        "core_modified": False,
    }
    save(ROOT / "local/e2e_real/pif040_configuration.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    main()
