"""Real Knowledge/PIF deferred-source regression on synthetic Paperless copies.

Uses the existing QA cluster and the frozen official 0.5.0 CLI/SDK. No PIF
internals, production archive, personal documents or host policy are modified.
Run baseline, reproduce (before the fix), then mixed, recover and revoke.
"""

import argparse
import asyncio
import copy
import hashlib
import io
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from datetime import timedelta
from uuid import uuid4

import httpx
import yaml
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pif_sdk import PIFClient
from reportlab.pdfgen import canvas

from knowledge.auth import Denied, Principal
from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless
from knowledge.pif_delivery import activate_delivery, bind_delivery, prepare_source
from knowledge.pif_sync import PIFReconciliationFailed, reconcile_pif
from knowledge.query import QueryService
from knowledge.sync import register_domains
from scripts import e2e_pif_050 as helpers
from scripts.e2e_model_document import provision, replace
from scripts.e2e_pif_prepare import pif, save
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/e2e_real/source050-deferred-20261103"
STATE = DIRECTORY / "state.private.json"
BASE = "http://127.0.0.1:18090"
SOURCE_ENV = "DEFERRED_SOURCE_TOKEN"
WRITER_ENV = "DEFERRED_WRITER_DSN"


def emit(stage, **values):
    print(json.dumps({"stage": stage, **values}), flush=True)


def mcp_rows(result):
    # stdio may encode each list item in a separate TextContent block, including
    # zero blocks for an empty list. Never inspect just the first item.
    if result.structuredContent is not None:
        value = result.structuredContent.get("result", result.structuredContent)
        assert isinstance(value, list)
        return value
    values = [json.loads(block.text) for block in result.content if block.type == "text"]
    return values[0] if len(values) == 1 and isinstance(values[0], list) else values


def fixture(label, version="R1", cycle=0):
    stream = io.BytesIO()
    pdf = canvas.Canvas(stream, invariant=1)
    pdf.drawString(40, 780, f"Documento sintético diferido {label}. Página 1 de 1.")
    pdf.drawString(40, 750, f"O telescópio tem referência SYN-DEFER-{label}-{version}.")
    pdf.drawString(40, 720, "Guardar o telescópio em local seco.")
    pdf.drawString(40, 690, f"Ciclo sintético de regressão {cycle}.")
    pdf.save()
    return stream.getvalue()


def request(archive, method, path, **kwargs):
    response = archive.request(method, path, **kwargs)
    response.raise_for_status()
    return response.json()


def upload(archive, state, label):
    if label in state["documents"]:
        return state["documents"][label]
    title = "Acceptance synthetic deferred " + state["suffix"] + " " + label + " cycle " + str(state.get("cycle", 0))
    body = fixture(label, cycle=state.get("cycle", 0))
    rows = request(archive, "GET", "/api/documents/", params={"title__iexact": title})["results"]
    if not rows:
        task = request(archive, "POST", "/api/documents/post_document/",
                       data={"title": title}, files={"document": (label + ".pdf", body, "application/pdf")})
        for _ in range(300):
            tasks = request(archive, "GET", "/api/tasks/", params={"task_id": task})["results"]
            if tasks and tasks[0]["status"] in {"success", "failure"}:
                save(DIRECTORY / (label + ".task.private.json"), tasks[0])
                assert tasks[0]["status"] == "success"
                break
            time.sleep(1)
        else:
            raise RuntimeError("Synthetic Paperless deadline")
        rows = request(archive, "GET", "/api/documents/", params={"title__iexact": title})["results"]
    assert len(rows) == 1
    identifier = rows[0]["id"]
    row = request(archive, "PATCH", f"/api/documents/{identifier}/", json={
        "owner": state["owner"], "document_type": state["document_type"], "tags": list(state["tags"].values()),
        "set_permissions": {"view": {"users": [state["source_user"]], "groups": []},
                            "change": {"users": [], "groups": []}},
    })
    assert row["page_count"] == 1 and f"SYN-DEFER-{label}-R1" in row["content"]
    original = archive.get(f"/api/documents/{identifier}/download/?original=true")
    original.raise_for_status()
    assert hashlib.sha256(original.content).digest() == hashlib.sha256(body).digest()
    state["documents"][label] = identifier
    state.setdefault("ocr", {})[label] = row["content"]
    save(STATE, state)
    return identifier


def prepare(archive, *, content_mode="ocr_text", extraction_model=None, processor_version="1.1.0"):
    if STATE.exists():
        state = json.loads(STATE.read_text())
    else:
        suffix = uuid4().hex[:8]
        database = "e2e_deferred_" + suffix
        roles = {kind: database + "_" + kind for kind in ["owner", "runtime", "writer"]}
        passwords = {kind: secrets.token_urlsafe(40) for kind in roles}
        state = {"state_path": str(STATE), "suffix": suffix, "database": database, "roles": roles,
                 "passwords": passwords, "documents": {}, "project": "knowledge_deferred_" + suffix,
                 "source_env": SOURCE_ENV, "writer_env": WRITER_ENV,
                 "environment": {"DEFERRED_" + kind.upper() + "_DSN":
                    f"postgresql://{roles[kind]}:{passwords[kind]}@127.0.0.1:55439/{database}"
                    for kind in roles}}
        save(STATE, state)
    if "source_token" not in state:
        users = request(archive, "GET", "/api/users/?page_size=100")["results"]
        state["owner"] = next(row["id"] for row in users if row["username"] == "labadmin")
        password = secrets.token_urlsafe(40)
        username = "kb-deferred-" + state["suffix"]
        user = request(archive, "POST", "/api/users/", json={"username": username, "password": password,
            "is_staff": False, "is_superuser": False, "is_active": True,
            "user_permissions": ["view_document", "view_tag", "view_documenttype"]})
        state.update(source_user=user["id"], source_token=request(archive, "POST", "/api/token/",
                                                               json={"username": username, "password": password})["token"])
        state["document_type"] = next(row["id"] for row in request(archive, "GET", "/api/document_types/?page_size=100")["results"] if row["name"] == "Manual")
        state["tags"] = {}
        save(STATE, state)
    for prefix in ["KB/Deferred/", "Indexacao/Deferred/"]:
        name = prefix + state["suffix"]
        if name not in state["tags"]:
            state["tags"][name] = request(archive, "POST", "/api/tags/", json={"name": name,
                "owner": state["owner"], "matching_algorithm": 0,
                "set_permissions": {"view": {"users": [state["source_user"]], "groups": []}}})["id"]
            save(STATE, state)
    for label in ["D1", "D2"]:
        upload(archive, state, label)
    original = json.loads((ROOT / "local/e2e_real/source050/state.private.json").read_text())
    chosen_model, chosen_revision = extraction_model or ("qwen3:8b", original["model_revision"])
    data = copy.deepcopy(original["domain"])
    data.update(id=state["database"], database=state["database"], dsn_env="DEFERRED_RUNTIME_DSN",
                migration_dsn_env="DEFERRED_OWNER_DSN",
                processing_profile="paperless-single-page-ai-v1" if content_mode == "ocr_text" else "paperless-archive-pages-ai-v1")
    data["route"].update(require_all_tags=["KB/Deferred/" + state["suffix"]],
        approval_tag="Indexacao/Deferred/" + state["suffix"], approved_owner_ids=[state["owner"]])
    data["answer_model"].update(model=chosen_model, revision=chosen_revision)
    domain = Domain.model_validate(data)
    state["environment"].update({SOURCE_ENV: state["source_token"], "KNOWLEDGE_OLLAMA_BASE": "http://127.0.0.1:11435",
                                  "PAPERLESS_API_BASE": BASE, "PAPERLESS_PUBLIC_URL": BASE})
    os.environ.update(state["environment"])
    provision(state, domain)
    registry = Registry.load().model_copy(update={"domains": [domain], "sync_token_env": SOURCE_ENV})
    with connection(os.environ[registry.control_dsn_env]) as conn:
        active = conn.execute("SELECT configuration FROM domains WHERE enabled=true AND id<>%s", (domain.id,)).fetchall()
    register_domains(registry.model_copy(update={"domains": [Domain.model_validate(r["configuration"]) for r in active] + [domain]}))
    if not state.get("configured"):
        pif("project", "add", state["project"])
        references = {"ref:source050_" + driver: "ref:deferred_" + driver for driver in ["paperless", "postgres", "llm", "embedding"]}
        for driver in ["paperless", "postgres", "llm", "embedding"]:
            value = json.loads((ROOT / "local/e2e_real/source050" / (driver + ".connection.private.json")).read_text())
            value["ref"] = references[value["ref"]]
            if driver == "paperless":
                value["secret_ref"] = "env:" + SOURCE_ENV
                value["config"].update(url=BASE, content_mode=content_mode,
                    required_tags=list(state["tags"].values()), blocked_tags=[], allowed_owners=[state["owner"]],
                    allowed_document_types=[state["document_type"]])
            if driver == "postgres":
                value["secret_ref"] = "env:" + WRITER_ENV
            if driver == "llm":
                value["config"].update(model=chosen_model, model_digest="sha256:" + chosen_revision)
            path = DIRECTORY / (driver + ".connection.private.json")
            save(path, value)
            pif("connections", "add", str(path), "--project", state["project"])
        pipeline = replace(copy.deepcopy(original["pipeline"]), references)
        pipeline.update(project_id=state["project"])
        for step in pipeline["processors"]:
            step["use"] = step["use"].split("@")[0] + "@" + processor_version
        pipeline["processors"][0]["with"].update(source_refs={}, single_page_only=content_mode == "ocr_text")
        path = ROOT / "processors/document_ai/releases" / processor_version
        if not path.is_dir() and processor_version == "1.1.0":
            path = ROOT / "processors/document_ai/dist"
        for name in ["document-prepare", "document-ai", "document-embeddings"]:
            pif("processor", "publish", str(path / ("pdkp_document_processors-" + processor_version + "-py3-none-any.whl")),
                "--manifest", str(path / (name + ".json")), "--project", state["project"])
            for operation in ["approve", "deploy"]:
                pif("processor", operation, "knowledge." + name + "@" + processor_version, "--project", state["project"])
        token = pif("identity", "issue", "--name", "deferred-qa", "--project", state["project"],
                    *[item for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"] for item in ["--scope", scope]],
                    *[item for ref in references.values() for item in ["--connection", ref]])["token"]
        state.update(pif_token=token, pipeline=pipeline, configured=True, model_revision=chosen_revision,
                     processor_release="knowledge.document-ai@" + processor_version)
    state.update(domain=domain.model_dump(), registry=registry.model_dump())
    save(STATE, state)
    return state


def counts(domain):
    facts_table = "core.documented_entities" if domain.adapter == "home" else "ingestion.proposals"
    with connection(domain.dsn()) as conn:
        result = {name: [dict(row) for row in conn.execute(statement).fetchall()] for name, statement in {
            "chunks": "SELECT pif_source,count(*) AS n FROM documents.chunks GROUP BY pif_source ORDER BY pif_source",
            "facts": "SELECT pif_source,count(*) AS n FROM " + facts_table + " GROUP BY pif_source ORDER BY pif_source",
            "vectors": "SELECT count(*) AS n,min(public.vector_dims(embedding)) AS dimension FROM search.chunk_embeddings",
            "states": "SELECT paperless_id,state FROM documents.sources ORDER BY paperless_id",
        }.items()}
    return result


def row_hashes(domain, document_id):
    with connection(domain.dsn()) as conn:
        return {name: sorted(hashlib.sha256(row["body"].encode()).hexdigest() for row in conn.execute(statement, (str(document_id),))) for name, statement in {
            "chunks": "SELECT to_jsonb(c)::text AS body FROM documents.chunks c WHERE pif_source=%s",
            "facts": "SELECT to_jsonb(c)::text AS body FROM ingestion.proposals c WHERE pif_source=%s",
            "vectors": "SELECT to_jsonb(e)::text AS body FROM search.chunk_embeddings e JOIN documents.chunks c ON c.id=e.chunk_id WHERE c.pif_source=%s",
        }.items()}


def configure_binding(state, registry, domain):
    path = DIRECTORY / "bindings.private.json"
    save(path, {"version": 1, "domains": {domain.id: {"endpoint": helpers.ENDPOINT,
        "token_env": "DEFERRED_CONTROL_TOKEN", "paperless_token_env": SOURCE_ENV, "project": state["project"],
        "pipeline_template": state["pipeline"], "processor_release": state["processor_release"],
        "model_revision": state["model_revision"]}}})
    os.environ.update(KNOWLEDGE_PIF_BINDINGS_FILE=str(path), DEFERRED_CONTROL_TOKEN=state["pif_token"])


def check_clients(state, registry, domain, stage, *, partial):
    """Temporary native HTTP API + real stdio MCP, with runtime-only secrets."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 18310))  # Refuse to interrupt another listener.
    directory = DIRECTORY / (stage + "-clients")
    directory.mkdir(mode=0o700, exist_ok=True)
    api_registry = registry.model_copy(update={"sync_token_env": "UNUSED_SYNC_TOKEN"})
    config = directory / "domains.private.yaml"
    config.write_text(yaml.safe_dump(api_registry.model_dump()))
    config.chmod(0o600)
    token = secrets.token_urlsafe(40)
    rag_cases = {}
    mcp_rag = False
    identities = directory / "identities.private.json"
    save(identities, {"identities": [{"id": "deferred-reader", "domains": [domain.id], "scopes": ["read"],
        "token_sha256": hashlib.sha256(token.encode()).hexdigest(), "expires_at": "2027-01-01T00:00:00Z",
        "paperless_token_env": "DEFERRED_QUERY_TOKEN"}]})
    minimal = {name: os.environ[name] for name in ["PATH", "LANG", "LC_ALL"] if name in os.environ}
    minimal["PYTHONPATH"] = str(ROOT / "src")
    environment = {**minimal, "KNOWLEDGE_CONFIG": str(config), "KNOWLEDGE_IDENTITIES_FILE": str(identities),
        registry.control_dsn_env: os.environ[registry.control_dsn_env], domain.dsn_env: domain.dsn(),
        registry.paperless_api_env: BASE, registry.paperless_public_env: BASE,
        "DEFERRED_QUERY_TOKEN": state["source_token"], "KNOWLEDGE_OLLAMA_BASE": "http://127.0.0.1:11435"}
    assert not any("MIGRATION" in key or "OWNER_DSN" in key or "WRITER_DSN" in key for key in environment)
    with (directory / "api.private.log").open("wb") as log:
        process = subprocess.Popen([sys.executable, "-m", "knowledge.cli", "serve", "--port", "18310"],
                                   env=environment, stdout=log, stderr=log)
        try:
            with httpx.Client(base_url="http://127.0.0.1:18310", trust_env=False, timeout=30) as client:
                for _ in range(60):
                    assert process.poll() is None, "Temporary QA API failed to start"
                    try:
                        if client.get("/healthz").status_code == 200:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.25)
                else:
                    raise RuntimeError("QA API readiness deadline")
                base = "/v1/domains/" + domain.id
                query = state.get("client_query", "telescópio")
                assert client.get("/v1/domains").status_code == 401
                client.headers["Authorization"] = "Bearer " + token
                assert client.get("/v1/domains/home/facts").status_code == 403
                response = client.post(base + "/search", json={"query": query, "mode": "lexical"})
                response.raise_for_status()
                retrieved = response.json()
                facts_path = "/documented-entities?limit=100" if domain.adapter == "home" else "/facts?state=any&limit=100"
                facts = client.get(base + facts_path)
                facts.raise_for_status()
                expected = 0 if partial else sum(row["n"] for row in counts(domain)["facts"])
                assert len(facts.json()) == expected
                assert (retrieved == []) if partial else bool(retrieved)
                first = client.get(base + f"/sources/{state['documents']['D1']}")
                assert first.status_code == (403 if partial or stage == "revoke" else 200)
                if state.get("verify_semantic"):
                    for mode in ["semantic", "hybrid"]:
                        response = client.post(base + "/search", json={"query": query, "mode": mode})
                        response.raise_for_status()
                        assert response.json()
                if state.get("client_question"):
                    response = client.post(base + "/answer", json={"question": state["client_question"]}, timeout=330)
                    response.raise_for_status()
                    answer = response.json()
                    assert answer["citations"] and answer["inference"]["gpu_verified"]
                    save(directory / "answer.private.json", answer)
                for case, check in state.get("client_questions", {}).items():
                    response = client.post(base + "/answer", json={"question": check["question"]}, timeout=330)
                    response.raise_for_status()
                    answer = response.json()
                    save(directory / (case + ".answer.private.json"), answer)
                    assert answer["physical_confirmation"] is False
                    if answer["inference"].get("inference_calls", 0) > 0:
                        assert answer["inference"]["gpu_verified"]
                    else:
                        assert answer["status"] == "unknown" and answer["citations"] == []
                    assert all(row["page"] >= 1 for row in answer["citations"])
                    if check.get("source_id") is None:
                        assert answer["status"] == "unknown" and answer["citations"] == []
                    else:
                        assert any(row["paperless_document_id"] == check["source_id"] for row in answer["citations"])
                    rag_cases[case] = {"status": "PASS", "answer_state": answer["status"],
                                       "citations": len(answer["citations"]),
                                       "generation_calls": answer["inference"].get("inference_calls", 0),
                                       "local_gpu": answer["inference"].get("gpu_verified", False)}

            async def mcp():
                nonlocal mcp_rag
                mcp_env = {**minimal, "KNOWLEDGE_API_BASE": "http://127.0.0.1:18310", "KNOWLEDGE_API_TOKEN": token}
                assert not any("DSN" in key or "DATABASE" in key for key in mcp_env)
                server = StdioServerParameters(command=sys.executable, args=["-m", "knowledge.mcp_server"], env=mcp_env)
                with (directory / "mcp.private.log").open("w") as errors:
                    async with stdio_client(server, errlog=errors) as (read, write):
                        async with ClientSession(read, write) as session:
                            await session.initialize()
                            assert len((await session.list_tools()).tools) == 9
                            result = await session.call_tool("search_domain_knowledge", {
                                "domain": domain.id, "query": query, "mode": "lexical", "limit": 20})
                            assert not result.isError
                            payload = mcp_rows(result)
                            save(directory / "mcp-shape.private.json", {"type": type(payload).__name__,
                                "keys": list(payload) if isinstance(payload, dict) else [],
                                "length": len(payload), "expected": len(retrieved),
                                "content_blocks": len(result.content)})
                            assert len(payload) == len(retrieved)
                            tool = "get_documented_home_entities" if domain.adapter == "home" else "get_domain_documentary_facts"
                            parameters = {"domain": domain.id, "limit": 100}
                            if domain.adapter != "home":
                                parameters["state"] = "any"
                            result = await session.call_tool(tool, parameters)
                            assert not result.isError and len(mcp_rows(result)) == expected
                            result = await session.call_tool("search_domain_knowledge", {"domain": "home", "query": "segredo"})
                            assert result.isError
                            if state.get("mcp_question"):
                                check = state["mcp_question"]
                                result = await session.call_tool("answer_domain_question", {
                                    "domain": domain.id, "question": check["question"]},
                                    read_timeout_seconds=timedelta(seconds=330))
                                assert not result.isError
                                answer = (result.structuredContent.get("result", result.structuredContent)
                                          if result.structuredContent is not None else json.loads(result.content[0].text))
                                save(directory / "mcp-answer.private.json", answer)
                                assert answer["inference"]["gpu_verified"] and answer["physical_confirmation"] is False
                                assert any(row["paperless_document_id"] == check["source_id"] and row["page"] >= 1
                                           for row in answer["citations"])
                                mcp_rag = True
            asyncio.run(mcp())
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=10)
    result = {"status": "PASS", "rest": True, "mcp_stdio": True, "tools": 9,
              "partial_hidden": partial, "retrieved": len(retrieved), "facts": expected,
              "anonymous_denied": True, "cross_domain_denied": True, "temporary_api_stopped": True}
    result.update(semantic_hybrid=bool(state.get("verify_semantic")), local_gpu_rag=bool(state.get("client_question")))
    result.update(rag_cases=rag_cases, mcp_local_gpu_rag=mcp_rag)
    save(directory / "result.json", result)
    return result


def execute(state, registry, domain, stage, partial=False):
    submitted = reconcile_pif(registry)
    with connection(os.environ[registry.control_dsn_env]) as conn:
        dispatch = conn.execute("SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC LIMIT 1", (domain.id,)).fetchone()
    status = helpers.workers(state, dispatch["pif_run_id"])
    with PIFClient(helpers.ENDPOINT, state["pif_token"], state["project"]) as client:
        audit = [row for row in client.request("GET", "/v1/logs") if row.get("body", {}).get("run_id") == status["id"]]
    save(DIRECTORY / (stage + ".audit.private.json"), audit)
    save(DIRECTORY / (stage + ".status.private.json"), status)
    if partial:
        assert status["state"] == "partially_succeeded" and status.get("error") is None
        try:
            reconcile_pif(registry)
        except PIFReconciliationFailed:
            pass
        else:
            raise AssertionError("Partial run must not activate")
        service = QueryService(registry, Principal("deferred-qa", frozenset({domain.id}), frozenset({"read"}), SOURCE_ENV))
        assert service.search(domain.id, "telescópio", mode="lexical") == []
        assert not any(row["state"] == "active" for row in counts(domain)["states"])
    else:
        assert status["state"] == "succeeded"
        reconcile_pif(registry)
        assert reconcile_pif(registry)["pending_pif_runs"] == 0
    events = [row["body"] for row in audit if row["event"] in {"inference_completed", "embedding_completed"}]
    assert events and all(row["metrics"]["gpu_verified"] == 1 for row in events)
    result = {"state": status["state"], "run_id": status["id"], "submitted": submitted,
              "counts": counts(domain), "local_gpu_verified": True,
              "llm_calls": sum(row["body"]["metrics"]["calls"] for row in audit if row["event"] == "inference_completed")}
    save(DIRECTORY / (stage + ".private.json"), result)
    check_clients(state, registry, domain, stage, partial=partial)
    emit(stage, status="PASS", pif_state=status["state"], llm_calls=result["llm_calls"])
    return result


def namespace_guard(state, registry, domain):
    """Negative SQL test of a foreign partition; never touches a personal DB."""
    assert domain.database.startswith("e2e_deferred_")
    run = json.loads((DIRECTORY / "revoke.private.json").read_text())
    source = Paperless(BASE, state["source_token"])
    try:
        prepared = prepare_source(registry, domain, source.get_document(state["documents"]["D2"]))
    finally:
        source.close()
    row_id = str(uuid4())
    marker = "SYNFOREIGNNAMESPACEMARKER"
    with PIFClient(helpers.ENDPOINT, state["pif_token"], state["project"]) as client:
        bind_delivery(domain, prepared, client=client, run_id=run["run_id"], project=state["project"])
        parameters = dict(client=client, run_id=run["run_id"], project=state["project"],
            pipeline=state["pipeline"]["pipeline_id"], target_ids=[t["id"] for t in state["pipeline"]["targets"]],
            processor_release=state["processor_release"], metrics={"model_revision": state["model_revision"]},
            execution_profile="source")
        try:
            with connection(domain.dsn()) as conn:
                conn.execute("INSERT INTO documents.chunks(id,source_id,chunk_no,page_no,content,content_hash,pif_project,pif_pipeline,pif_target,pif_source) "
                    "SELECT %s,%s,coalesce(max(chunk_no),0)+1,1,%s,%s,'foreign-qa','foreign-qa','chunks',%s FROM documents.chunks WHERE source_id=%s",
                    (row_id, prepared.source_id, marker, hashlib.sha256(marker.encode()).hexdigest(),
                     str(prepared.paperless_id), prepared.source_id))
            service = QueryService(registry, Principal("namespace-qa", frozenset({domain.id}), frozenset({"read"}), SOURCE_ENV))
            assert service.search(domain.id, marker, mode="lexical") == []
            try:
                activate_delivery(registry, domain, prepared, **parameters)
            except Denied as exc:
                assert str(exc) == "Explicit PIF namespace migration required"
            else:
                raise AssertionError("Foreign PIF partition must prevent activation")
        finally:
            with connection(domain.dsn()) as conn:
                conn.execute("DELETE FROM documents.chunks WHERE id=%s AND source_id=%s", (row_id, prepared.source_id))
            activate_delivery(registry, domain, prepared, **parameters)
    result = {"status": "PASS", "foreign_namespace_denied": True, "pending_content_hidden": True,
              "injected_qa_row_removed": True, "source_reactivated": True, "new_inference_calls": 0}
    save(DIRECTORY / "namespace-guard.json", result)
    emit("namespace", **result)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["baseline", "reproduce", "mixed", "recover", "revoke", "diagnose", "regression", "clients", "namespace"])
    stage = parser.parse_args().stage
    if stage == "regression":
        for step in ["baseline", "mixed", "recover", "revoke"]:
            result = subprocess.run([sys.executable, "-m", "scripts.e2e_source050_deferred", step],
                                    capture_output=True, timeout=1800)
            save(DIRECTORY / (step + ".driver.private.json"), {
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace"), "returncode": result.returncode})
            emit(step, status="PASS" if result.returncode == 0 else "FAIL")
            if result.returncode:
                raise RuntimeError("QA regression failed; inspect private diagnostics")
        return
    configure()
    os.environ.update(PYTHONPATH=str(ROOT / "local/pif-runtime-0.5.0"), PIF_HOME=str(ROOT / "local/e2e_real/pif050"), PIF_MODE="development")
    assert __import__("pif").__version__ == "0.5.0"
    assert __import__("pif_sdk").__version__ == "0.3.3"
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    helpers.DIRECTORY = DIRECTORY
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    with httpx.Client(base_url=BASE, trust_env=False, timeout=120,
                      headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"], "Accept": "application/json; version=10"}) as archive:
        if stage == "baseline" and STATE.exists():
            previous = json.loads(STATE.read_text())
            for label in ["D3", "D4"]:
                if label in previous["documents"]:
                    identifier = previous["documents"].pop(label)
                    request(archive, "PATCH", f"/api/documents/{identifier}/", json={"tags": []})
                    previous.setdefault("retired_synthetic_documents", []).append(identifier)
            previous["cycle"] = previous.get("cycle", 0) + 1
            save(STATE, previous)
        state = prepare(archive) if stage == "baseline" else json.loads(STATE.read_text())
        os.environ.update(state["environment"])
        registry = Registry.model_validate(state["registry"])
        domain = registry.domain(state["domain"]["id"])
        configure_binding(state, registry, domain)
        if stage == "namespace":
            namespace_guard(state, registry, domain)
            return
        if stage == "clients":
            check_clients(state, registry, domain, "baseline", partial=False)
            emit(stage, status="PASS")
            return
        if stage == "diagnose":
            import runpy

            status = json.loads((DIRECTORY / "baseline.status.private.json").read_text())
            with PIFClient(helpers.ENDPOINT, state["pif_token"], state["project"]) as client:
                client.retry(status["id"])
            observations = []

            def observe(frame, event, argument):
                if event == "exception" and "/pif/" in frame.f_code.co_filename:
                    observations.append({"module": frame.f_code.co_filename.rsplit("/", 1)[-1],
                        "line": frame.f_lineno, "type": argument[0].__name__})
                return observe

            sys.argv = ["pif", "worker", "--once"]
            sys.settrace(observe)
            try:
                runpy.run_module("pif.cli", run_name="__main__")
            except SystemExit:
                pass
            finally:
                sys.settrace(None)
                save(DIRECTORY / "worker-exceptions.private.json", observations)
                emit(stage, exceptions=observations[-12:])
            return
        if stage == "baseline":
            if (DIRECTORY / "reproduction.private.json").exists():
                request(archive, "PATCH", f"/api/documents/{state['documents']['D1']}/",
                        json={"content": state["ocr"]["D1"], "tags": list(state["tags"].values())})
                with connection(domain.dsn()) as conn:
                    conn.execute("UPDATE documents.sources SET reindex_nonce=gen_random_uuid() WHERE paperless_id=%s",
                                 (state["documents"]["D1"],))
            execute(state, registry, domain, stage)
            state["baseline_d1"] = row_hashes(domain, state["documents"]["D1"])
            assert all(state["baseline_d1"].values())
            save(STATE, state)
        elif stage in {"reproduce", "mixed"}:
            d1 = state["documents"]["D1"]
            request(archive, "PATCH", f"/api/documents/{d1}/", json={"content": ""})
            if stage == "reproduce":
                source = Paperless(BASE, state["source_token"])
                try:
                    prepare_source(registry, domain, source.get_document(d1))
                finally:
                    source.close()
                after = row_hashes(domain, d1)
                result = {"consumer_projection_preserved": after == state["baseline_d1"],
                          "before": {k: len(v) for k, v in state["baseline_d1"].items()},
                          "after": {k: len(v) for k, v in after.items()}}
                save(DIRECTORY / "reproduction.private.json", result)
                emit(stage, **result)
                return
            # Reproduction is a separate observation. A fresh baseline should
            # be restored through the real PIF before testing the fixed path.
            assert row_hashes(domain, d1) == state["baseline_d1"]
            for label in ["D3", "D4"]:
                upload(archive, state, label)
            request(archive, "PATCH", f"/api/documents/{state['documents']['D3']}/", json={"content": ""})
            d2 = state["documents"]["D2"]
            row = request(archive, "PATCH", f"/api/documents/{d2}/", json={"content": state["ocr"]["D2"].replace("D2-R1", "D2-R2")})
            assert "D2-R2" in row["content"]
            result = execute(state, registry, domain, stage, partial=True)
            assert row_hashes(domain, d1) == state["baseline_d1"]
            assert not any(row["pif_source"] == str(state["documents"]["D3"]) for row in result["counts"]["chunks"])
            assert {r["pif_source"] for r in result["counts"]["chunks"]} == {str(state["documents"][k]) for k in ["D1", "D2", "D4"]}
            save(DIRECTORY / "mixed-proof.json", {"status": "PASS", "old_projection_preserved": True,
                "new_empty_has_no_projection": True, "ready_sources_delivered": 2, "partial_not_activated": True})
        elif stage == "recover":
            for label in ["D1", "D3"]:
                request(archive, "PATCH", f"/api/documents/{state['documents'][label]}/", json={"content": state["ocr"][label]})
            result = execute(state, registry, domain, stage)
            assert len(result["counts"]["chunks"]) == 4
            assert result["counts"]["vectors"] == [{"n": 4, "dimension": 1024}]
            assert len(result["counts"]["facts"]) == 4
            assert all(row["state"] == "active" for row in result["counts"]["states"]
                       if row["paperless_id"] in state["documents"].values())
            before = {label: row_hashes(domain, identifier) for label, identifier in state["documents"].items()}
            reconcile_pif(registry)
            assert before == {label: row_hashes(domain, identifier) for label, identifier in state["documents"].items()}
            save(DIRECTORY / "recovery-proof.json", {"status": "PASS", "new_scan_succeeded": True,
                 "four_active_sources": True, "vectors": 4, "dimension": 1024, "idempotent_sql": True})
        else:
            d1 = state["documents"]["D1"]
            request(archive, "PATCH", f"/api/documents/{d1}/", json={"content": "", "tags": []})
            execute(state, registry, domain, stage)
            assert not any(row_hashes(domain, d1).values())
            save(DIRECTORY / "revocation-proof.json", {"status": "PASS", "revocation_over_empty_ocr": True})


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        stage_name = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].isalpha() else "unknown"
        save(DIRECTORY / ("error-" + stage_name + ".private.json"), {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        emit("error", status="FAIL", error_type=type(exc).__name__, details="private")
        sys.exit(1)
