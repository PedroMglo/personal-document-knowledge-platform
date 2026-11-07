"""Prepare a restricted real-document domain using only the frozen PIF0.5 CLI.

No source original, ACL, classification or existing projection is modified.
"""

import copy
import dataclasses
import json
import os
import secrets
from uuid import uuid4

from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless
from knowledge.pif_delivery import prepare_source
from knowledge.sync import register_domains
from scripts.e2e_model_document import provision
from scripts.e2e_pif_prepare import MODEL_DIGEST, pif, save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.lab_env import ROOT, configure


def main():
    os.umask(0o077)
    configure()
    original = json.loads(PRIVATE_STATE.read_text())
    directory = ROOT / "local/e2e_real/source050-real"
    directory.mkdir(mode=0o700, exist_ok=True)
    path = directory / "state.private.json"
    if path.exists():
        state = json.loads(path.read_text())
    else:
        database = "e2e_source050_real_" + uuid4().hex[:8]
        roles = {kind: database + "_" + kind for kind in ["owner", "runtime", "writer"]}
        passwords = {kind: secrets.token_urlsafe(40) for kind in roles}
        env = {
            name: f"postgresql://{roles[kind]}:{passwords[kind]}@127.0.0.1:55439/{database}"
            for name, kind in [
                ("PIF050_PRIVATE_RUNTIME_DSN", "runtime"),
                ("PIF050_PRIVATE_OWNER_DSN", "owner"),
                ("PIF050_PRIVATE_WRITER_DSN", "writer"),
            ]
        }
        env.update(
            PIF050_PRIVATE_SOURCE_TOKEN=original["private_paperless_token"],
            KNOWLEDGE_OLLAMA_BASE="http://127.0.0.1:11435",
        )
        data = copy.deepcopy(original["domain"])
        data.update(
            id=database,
            database=database,
            dsn_env="PIF050_PRIVATE_RUNTIME_DSN",
            migration_dsn_env="PIF050_PRIVATE_OWNER_DSN",
            route_revision=1,
        )
        state = {
            "state_path": str(path),
            "database": database,
            "roles": roles,
            "passwords": passwords,
            "domain": data,
            "environment": env,
            "project": "knowledge_private050",
            "model_revision": MODEL_DIGEST,
            "processor_release": "knowledge.home-ai@1.1.0",
        }
        save(path, state)
    os.environ.update(state["environment"])
    domain = Domain.model_validate(state["domain"])
    provision(state, domain)
    registry = Registry.load().model_copy(update={"sync_token_env": "PIF050_PRIVATE_SOURCE_TOKEN"})
    with connection(os.environ[registry.control_dsn_env]) as conn:
        active = conn.execute(
            "SELECT configuration FROM domains WHERE enabled=true AND id<>%s", (domain.id,)
        ).fetchall()
    register_domains(
        registry.model_copy(
            update={"domains": [Domain.model_validate(row["configuration"]) for row in active] + [domain]}
        )
    )
    registry = registry.model_copy(update={"domains": [domain]})
    reader = Paperless(
        os.environ[registry.paperless_api_env], state["environment"]["PIF050_PRIVATE_SOURCE_TOKEN"]
    )
    try:
        assert {row["id"] for row in reader.objects("documents")} == {original["prepared"]["paperless_id"]}
        doc = reader.get_document(original["prepared"]["paperless_id"])
        assert (
            doc.fingerprint == original["prepared"]["fingerprint"]
            and doc.metadata_revision == original["prepared"]["metadata_revision"]
        )
        prepared = prepare_source(registry, domain, doc)
    finally:
        reader.close()
    if not state.get("configured"):
        pif("project", "add", state["project"])
        for file in (ROOT / "local/e2e_real/pif040-config" / original["project"]).glob("*.json"):
            value = json.loads(file.read_text())
            if "driver" not in value:
                continue
            driver = value["driver"]
            value["ref"] = "ref:private050_" + driver
            if driver == "paperless":
                value["secret_ref"] = "env:PIF050_PRIVATE_SOURCE_TOKEN"
            if driver == "postgres":
                value["secret_ref"] = "env:PIF050_PRIVATE_WRITER_DSN"
                for dataset in value["config"]["datasets"].values():
                    dataset["partitioning"] = "source"
            save(directory / (driver + ".connection.private.json"), value)
            pif(
                "connections",
                "add",
                str(directory / (driver + ".connection.private.json")),
                "--project",
                state["project"],
            )
        pipeline = copy.deepcopy(original["pipeline_definition"])
        pipeline.update(
            project_id=state["project"],
            pipeline_id="bounded-private-archive",
            revision=1,
            execution={"profile": "source", "units_per_claim": 1},
        )
        pipeline["source"]["connection_ref"] = "ref:private050_paperless"
        for t in pipeline["targets"]:
            t["connection_ref"] = "ref:private050_postgres"
        for step in pipeline["processors"]:
            step["use"] = step["use"].split("@")[0] + "@1.1.0"
            if "provider_ref" in step["with"]:
                step["with"]["provider_ref"] = "ref:private050_" + (
                    "embedding" if "embeddings@" in step["use"] else "llm"
                )
        for name in ["home-prepare", "home-ai", "home-embeddings"]:
            pif(
                "processor",
                "publish",
                str(ROOT / "processors/home_ai/dist/pdkp_home_processors-1.1.0-py3-none-any.whl"),
                "--manifest",
                str(ROOT / "processors/home_ai/dist" / (name + ".json")),
                "--project",
                state["project"],
            )
            pif("processor", "approve", "knowledge." + name + "@1.1.0", "--project", state["project"])
            pif("processor", "deploy", "knowledge." + name + "@1.1.0", "--project", state["project"])
        state["pif_token"] = pif(
            "identity",
            "issue",
            "--name",
            "private050-runner",
            "--project",
            state["project"],
            *[
                x
                for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"]
                for x in ["--scope", scope]
            ],
            *[
                x
                for driver in ["paperless", "postgres", "llm", "embedding"]
                for x in ["--connection", "ref:private050_" + driver]
            ],
        )["token"]
        state.update(pipeline=pipeline, configured=True)
    state.update(
        registry=registry.model_dump(),
        prepared=dataclasses.asdict(prepared),
        documents={"DOC-003": prepared.paperless_id},
        writer_env="PIF050_PRIVATE_WRITER_DSN",
        source_env="PIF050_PRIVATE_SOURCE_TOKEN",
        expected_llm_calls=16,
        queries=["pavimento", "isolamento"],
    )
    save(path, state)
    print(
        json.dumps(
            {
                "real_source050_prepared": True,
                "existing_document_unchanged": True,
                "new_database": domain.database,
                "targets": len(state["pipeline"]["targets"]),
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/source050-real/prepare_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}),
            flush=True,
        )
        raise SystemExit(1)
