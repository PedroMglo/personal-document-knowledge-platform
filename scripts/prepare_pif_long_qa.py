"""Allocate a fresh disposable HOME destination for the authorized 83-page case.

Uses only the existing QA PostgreSQL55439 and restored Paperless18090. PIF owns
dev catalog/admission/execution. This prepares an explicit minimal handoff, not
an engine, extraction script or run; owner credentials never enter the handoff.
"""

import copy
import hashlib
import json
import os
import secrets
from contextlib import closing
from uuid import uuid4

from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless
from knowledge.sync import register_domains
from scripts.e2e_model_document import provision, replace
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure
from scripts.prepare_pif_central_pilot import BASE
from scripts.prepare_pif_central_pilot import DIRECTORY as PILOT
from scripts.prepare_pif_central_pilot import STATE as PILOT_STATE

DIRECTORY = ROOT / "local/development/pif-long-document-qa"
STATE = DIRECTORY / "state.private.json"
HANDOFF = DIRECTORY / "handoff"


def main():
    os.umask(0o077)
    configure()
    DIRECTORY.mkdir(parents=True, mode=0o700, exist_ok=True)
    if (HANDOFF / "manifest.private.json").exists():
        print(json.dumps({"status": "ALREADY_PREPARED", "new_pif_runs": 0}))
        return
    previous = json.loads(PILOT_STATE.read_text())["domains"]["home"]
    original_case = json.loads((PILOT / "final-real/state.private.json").read_text())
    assert original_case["prepared"] and original_case["pages"] == 83
    assert BASE == "http://127.0.0.1:18090"
    with closing(Paperless(BASE, previous["source_token"])) as reader:
        visible = reader.objects("documents")
        assert {row["id"] for row in visible} == {original_case["paperless_id"]}
        source = reader.get_document(original_case["paperless_id"])
        assert source and source.raw["page_count"] == 83 and source.raw["has_archive_version"] is True
    if STATE.exists():
        state = json.loads(STATE.read_text())
    else:
        suffix = uuid4().hex[:8]
        database = "e2e_budget_home_" + suffix
        roles = {kind: database + "_" + kind for kind in ("owner", "runtime", "writer")}
        passwords = {kind: secrets.token_urlsafe(40) for kind in roles}
        prefix = "QA009_HOME"
        environment = {prefix + "_" + kind.upper() + "_DSN":
                       f"postgresql://{roles[kind]}:{passwords[kind]}@127.0.0.1:55439/{database}"
                       for kind in roles}
        environment.update({prefix + "_SOURCE_TOKEN": previous["source_token"],
                            "PAPERLESS_API_BASE": BASE, "PAPERLESS_PUBLIC_URL": BASE,
                            "KNOWLEDGE_OLLAMA_BASE": "http://127.0.0.1:11435"})
        data = copy.deepcopy(previous["domain"])
        data.update(id=database, database=database, dsn_env=prefix + "_RUNTIME_DSN",
                    migration_dsn_env=prefix + "_OWNER_DSN", route_revision=1)
        state = {"state_path": str(STATE), "database": database, "roles": roles, "passwords": passwords,
                 "environment": environment, "domain": data, "prefix": prefix,
                 "project": "knowledge.qa009.home." + suffix, "pipeline": "document-index-v1",
                 "paperless_id": source.id, "document_alias": "DOC-003", "pages": 83}
        save(STATE, state)
    assert state["paperless_id"] == source.id and state["database"].startswith("e2e_budget_home_")
    os.environ.update(state["environment"])
    domain = Domain.model_validate(state["domain"])
    provision(state, domain)
    registry = Registry.load().model_copy(update={"domains": [domain],
                                                "sync_token_env": state["prefix"] + "_SOURCE_TOKEN"})
    with connection(os.environ[registry.control_dsn_env]) as conn:
        active = conn.execute("SELECT configuration FROM domains WHERE enabled=true AND id<>%s",
                              (domain.id,)).fetchall()
    register_domains(registry.model_copy(update={
        "domains": [Domain.model_validate(row["configuration"]) for row in active] + [domain]}))
    save(DIRECTORY / "registry.private.json", registry.model_dump())
    HANDOFF.mkdir(mode=0o700, exist_ok=True)
    refs = {driver: "ref:qa009_" + driver + "_v1" for driver in ("paperless", "postgres", "llm", "embedding")}
    paths = []
    for driver, ref in refs.items():
        value = json.loads((PILOT / ("home." + driver + ".connection.private.json")).read_text())
        value["ref"] = ref
        if driver == "paperless":
            assert value["config"]["url"] == BASE and value["config"]["content_mode"] == "archive_pages"
            value["secret_ref"] = "env:" + state["prefix"] + "_SOURCE_TOKEN"
        elif driver == "postgres":
            value["secret_ref"] = "env:" + state["prefix"] + "_WRITER_DSN"
        else:
            assert value["config"]["require_gpu"] is True
            assert value["config"]["endpoint"] == "http://127.0.0.1:11435"
            if driver == "llm":
                value["config"].update(batch_timeout_seconds=10800, timeout_seconds=1800)
        path = HANDOFF / (driver + ".connection.private.json")
        save(path, value)
        paths.append(path)
    template = json.loads((ROOT / "contracts/pif-onboarding-v2/home.pipeline.json").read_text())
    replacements = {"ref:knowledge_home_" + driver + "_v1": ref for driver, ref in refs.items()}
    template = replace(template, replacements)
    template["project_id"] = state["project"]
    template["pipeline_id"] = state["pipeline"]
    template["execution"].update(profile="source", units_per_claim=1, max_attempts=1)
    assert not template["processors"][1]["with"].get("extraction_page_numbers")
    path = HANDOFF / "pipeline.private.json"
    save(path, template)
    paths.append(path)
    path = HANDOFF / "worker-values.private.json"
    save(path, {state["prefix"] + name: state["environment"][state["prefix"] + name]
                for name in ("_SOURCE_TOKEN", "_WRITER_DSN")})
    paths.append(path)
    manifest = {"status": "PREPARED_NOT_REGISTERED_NOT_RUN", "environment": "PIF_DEV_ONLY",
                "project": state["project"], "pipeline": state["pipeline"],
                "database": state["database"], "writer_role": state["roles"]["writer"],
                "paperless_visible_sources": 1, "document_alias": "DOC-003", "document_pages": 83,
                "selected_releases": ["knowledge.home-" + kind + "@1.1.0"
                                      for kind in ("prepare", "ai", "embeddings")],
                "baseline_contract_manifest": str(ROOT / "contracts/pif-onboarding-v2/manifest.json"),
                "source_acl_or_originals_changed": False, "production_modified": False,
                "batch_timeout_seconds": 10800, "http_timeout_seconds": 1800, "max_attempts": 1,
                "files": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths},
                "model_runtime_owner": "Knowledge; existing network-isolated GPU backend and local relay11435",
                "runner_scopes": ["catalog:read", "runs:read", "runs:write"],
                "verifier_scopes": ["runs:read", "audit:read"]}
    save(HANDOFF / "manifest.private.json", manifest)
    state["prepared"] = True
    save(STATE, state)
    print(json.dumps({"status": manifest["status"], "project": state["project"],
                      "database": state["database"], "handoff": str(HANDOFF),
                      "manifest_sha256": hashlib.sha256((HANDOFF / "manifest.private.json").read_bytes()).hexdigest(),
                      "pif_runs": 0, "inference_calls": 0, "production_writes": 0}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        save(DIRECTORY / "error.private.json", {"error_type": type(exc).__name__})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
