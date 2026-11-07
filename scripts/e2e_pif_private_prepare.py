"""Authorize DOC-003 only for local processing in an isolated restricted domain.

No original file is accessed or modified. The Paperless service identity has
read-only access to this document; existing house agents receive no new grants.
Uses the public PIF CLI/SDK contracts and already prepared disposable SQL sink.
"""

import copy
import dataclasses
import hashlib
import json
import os
import secrets
import tomllib

import httpx
from pif_sdk import PIFClient

from knowledge.config import Domain, LocalLLMConfig, Registry
from knowledge.paperless import Paperless
from knowledge.pif_delivery import prepare_source
from knowledge.sync import register_domains
from scripts.e2e_pif_prepare import MODEL_DIGEST, STATE, pif, save
from scripts.lab_env import ROOT, configure

PRIVATE_STATE = ROOT / "local/e2e_real/pif_real.private.json"
PROJECT = "knowledge_private_validation"
PIPELINE = "housing-archive-local"


def main():
    configure()
    version = tomllib.loads((ROOT / "processors/home_ai/pyproject.toml").read_text())["project"]["version"]
    os.umask(0o077)
    synthetic = json.loads(STATE.read_text())
    state = json.loads(PRIVATE_STATE.read_text()) if PRIVATE_STATE.exists() else copy.deepcopy(synthetic)
    os.environ.update(state["environment"])
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(tokens)
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    imported = json.loads((ROOT / "local/e2e_real/paperless_import.private.json").read_text())
    document_id = imported["DOC-003"]["paperless_id"]
    denied_ids = [imported[key]["paperless_id"] for key in ["DOC-001", "DOC-002"]]
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=60,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        response = client.get(f"/api/documents/{document_id}/")
        response.raise_for_status()
        raw = response.json()
        assert raw["title"] == "Private validation DOC-003" and raw["page_count"] == 83
        if "paperless_before" not in state:
            state["paperless_before"] = raw
            state["project"] = PROJECT
            state["pipeline"] = PIPELINE
            save(PRIVATE_STATE, state)
        tags = {row["name"]: row["id"] for row in client.get("/api/tags/?page_size=100").json()["results"]}
        for name in ["KB/PrivateValidation", "Indexacao/PrivateValidation"]:
            if name not in tags:
                response = client.post(
                    "/api/tags/", json={"name": name, "owner": raw["owner"], "matching_algorithm": 0}
                )
                response.raise_for_status()
                tags[name] = response.json()["id"]
        if not state.get("private_paperless_token"):
            users = client.get("/api/users/?page_size=100").json()["results"]
            # Never take over or reset a pre-existing account from another run.
            name = "kb-e2e-local-" + secrets.token_hex(4)
            assert not any(row["username"] == name for row in users)
            password = secrets.token_urlsafe(48)
            response = client.post(
                "/api/users/",
                json={
                    "username": name,
                    "password": password,
                    "is_staff": False,
                    "is_superuser": False,
                    "is_active": True,
                    "user_permissions": ["view_document", "view_tag", "view_documenttype"],
                },
            )
            response.raise_for_status()
            state["private_paperless_user_id"] = response.json()["id"]
            response = client.post("/api/token/", json={"username": name, "password": password})
            response.raise_for_status()
            state["private_paperless_token"] = response.json()["token"]
            save(PRIVATE_STATE, state)
        for name in ["KB/PrivateValidation", "Indexacao/PrivateValidation"]:
            response = client.patch(
                f"/api/tags/{tags[name]}/",
                json={
                    "set_permissions": {
                        "view": {"users": [state["private_paperless_user_id"]], "groups": []},
                        "change": {"users": [], "groups": []},
                    }
                },
            )
            response.raise_for_status()
        types = client.get("/api/document_types/?page_size=100").json()["results"]
        manual = next(row["id"] for row in types if row["name"] == "Manual")
        response = client.patch(
            f"/api/documents/{document_id}/",
            json={
                "tags": [
                    tags["Sensivel/Restrito"],
                    tags["KB/PrivateValidation"],
                    tags["Indexacao/PrivateValidation"],
                ],
                "document_type": manual,
                "set_permissions": {
                    "view": {"users": [state["private_paperless_user_id"]], "groups": []},
                    "change": {"users": [], "groups": []},
                },
            },
        )
        response.raise_for_status()
        for token in [
            tokens["PAPERLESS_READER_TOKEN"],
            tokens["PAPERLESS_SYNC_TOKEN"],
            tokens["PAPERLESS_OUTSIDER_TOKEN"],
        ]:
            assert client.get(
                f"/api/documents/{document_id}/", headers={"Authorization": "Token " + token}
            ).status_code in (403, 404)
        for other_id in denied_ids:
            assert client.get(
                f"/api/documents/{other_id}/",
                headers={"Authorization": "Token " + state["private_paperless_token"]},
            ).status_code in (403, 404)
    environment = state["environment"]
    environment["PAPERLESS_PRIVATE_READER_TOKEN"] = state["private_paperless_token"]
    environment["PIF_TEST_PAPERLESS_TOKEN"] = state["private_paperless_token"]
    os.environ.update(environment)
    data = copy.deepcopy(synthetic["domain"])
    data.update(
        route_revision=synthetic["domain"]["route_revision"] + 1,
        sensitivity="restricted",
        allow_restricted=True,
        processing_profile="paperless-archive-pages-ai-v1",
    )
    data["route"].update(
        require_all_tags=["KB/PrivateValidation", "Sensivel/Restrito"],
        deny_any_tags=["Rever/Indexacao"],
        approval_tag="Indexacao/PrivateValidation",
    )
    data["answer_model"] = LocalLLMConfig(model="qwen3:8b", revision=MODEL_DIGEST).model_dump()
    domain = Domain.model_validate(data)
    original = Registry.load()
    registry = original.model_copy(
        update={"domains": original.domains + [domain], "sync_token_env": "PAPERLESS_PRIVATE_READER_TOKEN"}
    )
    register_domains(registry)
    paperless = Paperless("http://127.0.0.1:18080", state["private_paperless_token"])
    try:
        document = paperless.get_document(document_id)
    finally:
        paperless.close()
    assert document
    prepared = prepare_source(registry, domain, document)
    quality = json.loads((ROOT / "local/e2e_real/ocr_quality.private.json").read_text())["pages"]
    selection = set()
    for topic in [
        "flooring",
        "insulation",
        "windows",
        "hot_water",
        "climate",
        "energy",
        "maintenance",
        "rooms",
    ]:
        ranked = sorted(quality, key=lambda row: row["topics"][topic], reverse=True)
        if ranked and ranked[0]["topics"][topic] > 0:
            selection.add(ranked[0]["physical_page"])
    assert selection and len(selection) <= 8
    directory = ROOT / "local/e2e_real/pif-real-config"
    directory.mkdir(mode=0o700, exist_ok=True)
    pif("project", "add", PROJECT)
    for path in sorted((ROOT / "local/e2e_real/pif-synthetic-config").glob("*.json")):
        if path.name == "pipeline.json":
            continue
        connection = json.loads(path.read_text())
        connection.update(api_version="pif/connection/v1", kind="connection")
        if connection["driver"] == "paperless":
            connection["config"].update(
                scope="private_housing",
                classification="restricted",
                api_version=10,
                content_mode="archive_pages",
                required_tags=[
                    tags[name] for name in [*domain.route.require_all_tags, domain.route.approval_tag]
                ],
                blocked_tags=[tags["Rever/Indexacao"]],
                allowed_document_types=[manual],
                max_pdf_pages=100,
                max_archive_bytes=64 * 1024 * 1024,
                pdf_timeout_seconds=180,
                pdf_memory_mb=768,
            )
        if connection["driver"] == "llm":
            connection["config"]["timeout_seconds"] = 3600
        target = directory / path.name
        save(target, connection)
        pif("connections", "add", str(target), "--project", PROJECT)
    wheel = ROOT / f"processors/home_ai/dist/pdkp_home_processors-{version}-py3-none-any.whl"
    for name in ["home-prepare", "home-ai", "home-embeddings"]:
        pif(
            "processor",
            "publish",
            str(wheel),
            "--manifest",
            str(ROOT / f"processors/home_ai/dist/{name}.json"),
            "--project",
            PROJECT,
        )
        pif("processor", "approve", f"knowledge.{name}@{version}", "--project", PROJECT)
        pif("processor", "deploy", f"knowledge.{name}@{version}", "--project", PROJECT)
    # The synthetic token belongs to a different project and must never be reused.
    if state.get("private_pif_token"):
        token = state["private_pif_token"]
    else:
        token = pif(
            "identity",
            "issue",
            "--name",
            "knowledge-private-local-runner",
            "--project",
            PROJECT,
            *[
                x
                for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"]
                for x in ["--scope", scope]
            ],
            *[
                x
                for ref in ["paperless_home", "local_llm", "local_embedding", "home_sink"]
                for x in ["--connection", "ref:" + ref]
            ],
        )["token"]
        state["private_pif_token"] = token
    pipeline = copy.deepcopy(synthetic["pipeline_definition"])
    pipeline.update(project_id=PROJECT, pipeline_id=PIPELINE)
    pipeline["policy"]["classification_scopes"] = ["private_housing"]
    for step in pipeline["processors"]:
        step["use"] = step["use"].split("@")[0] + "@" + version
    pipeline["processors"][0]["with"] = {
        "source_refs": {str(document_id): prepared.processor_reference()},
        "extraction_page_numbers": sorted(selection),
        "chunk_size": 4000,
    }
    pipeline["revision"] = (
        int(hashlib.sha256(json.dumps(pipeline, sort_keys=True).encode()).hexdigest()[:12], 16) + 1
    )
    save(directory / "pipeline.json", pipeline)
    state.update(
        project=PROJECT,
        pipeline=PIPELINE,
        pif_token=token,
        environment=environment,
        domain=domain.model_dump(),
        registry=registry.model_dump(),
        prepared=dataclasses.asdict(prepared),
        pipeline_definition=pipeline,
        processor_release="knowledge.home-ai@" + version,
        model_revision=MODEL_DIGEST,
        pif_code_version="0.3.2",
        extraction_pages=sorted(selection),
        archive_pages=83,
        real_source=True,
    )
    save(PRIVATE_STATE, state)
    with PIFClient("http://127.0.0.1:18765", token, PROJECT) as sdk:
        plan = sdk.plan(pipeline)
        assert len(plan["effects"]) == 9
    print(
        json.dumps(
            {
                "status": "prepared",
                "real_source": True,
                "archive_pages": 83,
                "ai_selected_pages": sorted(selection),
                "targets": 9,
                "maintenance_reader_denied": True,
                "financial_sources_denied": True,
                "database": domain.database,
            }
        )
    )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/pif_private_prepare_error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "pif_private_prepare_error.private.json",
                }
            )
        )
        raise SystemExit(1)
