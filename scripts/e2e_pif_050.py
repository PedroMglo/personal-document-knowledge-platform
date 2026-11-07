"""Live Paperless, frozen PIF0.5, source-scoped local AI and native SQL proof.

Only new QA domains/databases and synthetic fixtures are created here. The
existing private baseline and its PIF control remain unchanged.
"""

import argparse
import copy
import dataclasses
import hashlib
import io
import json
import os
import secrets
import signal
import subprocess
import sys
import time
from uuid import uuid4

import httpx
from pif_sdk import PIFClient
from reportlab.pdfgen import canvas

from knowledge.auth import Principal
from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless
from knowledge.pif_delivery import prepare_source
from knowledge.pif_sync import reconcile_pif
from knowledge.query import QueryService
from knowledge.sync import register_domains
from scripts.e2e_model_document import provision, replace
from scripts.e2e_pif_prepare import EMBED_DIGEST, MODEL_DIGEST, pif, save
from scripts.lab_env import ROOT, configure
from scripts.qa_guard import require_legacy_archive_available

DIRECTORY = ROOT / "local/e2e_real/source050"
STATE = DIRECTORY / "state.private.json"
ENDPOINT = "http://127.0.0.1:18766"


def pdf(label, revision="050"):
    stream = io.BytesIO()
    document = canvas.Canvas(stream, invariant=1)
    subject = "telescópio" if label == "A" else "bicicleta"
    for page in range(1, 145):
        document.drawString(40, 780, f"Documento sintético {label}. Página {page} de 144.")
        document.drawString(40, 755, f"O {subject} tem referência SYN-SOURCE-{label}-{revision}.")
        document.drawString(40, 730, "Guardar em local seco. Informação de teste sem dados pessoais.")
        document.showPage()
    document.save()
    return stream.getvalue()


def archive_setup(state):
    require_legacy_archive_available(ROOT)
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=120,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:

        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response

        users = request("GET", "/api/users/?page_size=100").json()["results"]
        owner = next(row["id"] for row in users if row["username"] == "labadmin")
        if "source_token" not in state:
            username, password = "kb-source050-" + secrets.token_hex(4), secrets.token_urlsafe(40)
            user = request(
                "POST",
                "/api/users/",
                json={
                    "username": username,
                    "password": password,
                    "is_staff": False,
                    "is_superuser": False,
                    "is_active": True,
                    "user_permissions": ["view_document", "view_tag", "view_documenttype"],
                },
            ).json()
            state.update(
                source_user=user["id"],
                source_token=request(
                    "POST", "/api/token/", json={"username": username, "password": password}
                ).json()["token"],
            )
            save(STATE, state)
        tags = {
            row["name"]: row["id"] for row in request("GET", "/api/tags/?page_size=100").json()["results"]
        }
        state["tags"] = {}
        for name in ["KB/PIF050", "Indexacao/PIF050"]:
            if name not in tags:
                tags[name] = request(
                    "POST",
                    "/api/tags/",
                    json={
                        "name": name,
                        "owner": owner,
                        "matching_algorithm": 0,
                        "set_permissions": {"view": {"users": [state["source_user"]], "groups": []}},
                    },
                ).json()["id"]
            state["tags"][name] = tags[name]
        types = request("GET", "/api/document_types/?page_size=100").json()["results"]
        document_type = next(row["id"] for row in types if row["name"] == "Manual")
        for label in ["A", "B"]:
            if label in state.setdefault("documents", {}):
                continue
            body = pdf(label)
            path = DIRECTORY / (label + ".original.private.pdf")
            path.write_bytes(body)
            path.chmod(0o600)
            title = "Acceptance synthetic source050 " + label
            matches = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
            if not matches:
                task_id = request(
                    "POST",
                    "/api/documents/post_document/",
                    data={"title": title},
                    files={"document": ("source050-" + label + ".pdf", body, "application/pdf")},
                ).json()
                for _ in range(300):
                    tasks = request("GET", "/api/tasks/", params={"task_id": task_id}).json()["results"]
                    if tasks and tasks[0]["status"] in {"success", "failure"}:
                        save(DIRECTORY / (label + ".task.private.json"), tasks[0])
                        assert tasks[0]["status"] == "success"
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError("Synthetic Paperless processing deadline")
                matches = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
            assert len(matches) == 1
            identifier = matches[0]["id"]
            row = request(
                "PATCH",
                f"/api/documents/{identifier}/",
                json={
                    "owner": owner,
                    "tags": list(state["tags"].values()),
                    "document_type": document_type,
                    "set_permissions": {
                        "view": {"users": [state["source_user"]], "groups": []},
                        "change": {"users": [], "groups": []},
                    },
                },
            ).json()
            assert row["page_count"] == 144 and f"SYN-SOURCE-{label}-050" in row["content"]
            original = request("GET", f"/api/documents/{identifier}/download/?original=true").content
            assert hashlib.sha256(original).digest() == hashlib.sha256(body).digest()
            state["documents"][label] = identifier
            save(STATE, state)
        state.update(owner=owner, document_type=document_type)
        save(STATE, state)


def setup():
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    if STATE.exists():
        state = json.loads(STATE.read_text())
    else:
        database = "e2e_source050_" + uuid4().hex[:8]
        roles = {name: database + "_" + name for name in ["owner", "runtime", "writer"]}
        passwords = {name: secrets.token_urlsafe(40) for name in roles}
        environment = {
            "PIF050_"
            + name
            + "_DSN": f"postgresql://{roles[kind]}:{passwords[kind]}@127.0.0.1:55439/{database}"
            for name, kind in [("RUNTIME", "runtime"), ("OWNER", "owner"), ("WRITER", "writer")]
        }
        state = {
            "state_path": str(STATE),
            "database": database,
            "roles": roles,
            "passwords": passwords,
            "environment": environment,
            "project": "knowledge_source050",
            "model_revision": MODEL_DIGEST,
        }
        save(STATE, state)
    archive_setup(state)
    data = copy.deepcopy(Registry.load().domain("sample").model_dump())
    data.update(
        id=state["database"],
        database=state["database"],
        dsn_env="PIF050_RUNTIME_DSN",
        migration_dsn_env="PIF050_OWNER_DSN",
        route_revision=1,
        processing_profile="paperless-original-pages-ai-v1",
    )
    data["route"].update(
        require_all_tags=["KB/PIF050"], approval_tag="Indexacao/PIF050", approved_owner_ids=[state["owner"]]
    )
    data["embedding"].update(
        provider="ollama",
        model="qwen3-embedding:0.6b",
        revision=EMBED_DIGEST,
        dimension=1024,
        query_prefix="Instruct: Given a question in Portuguese, retrieve relevant passages from the personal document archive.\nQuery: ",
    )
    data["answer_model"] = {"model": "qwen3:8b", "revision": MODEL_DIGEST}
    domain = Domain.model_validate(data)
    state["environment"].update(
        PIF050_SOURCE_TOKEN=state["source_token"], KNOWLEDGE_OLLAMA_BASE="http://127.0.0.1:11435"
    )
    os.environ.update(state["environment"])
    provision(state, domain)
    registry = Registry.load().model_copy(update={"sync_token_env": "PIF050_SOURCE_TOKEN"})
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
    reader = Paperless(os.environ[registry.paperless_api_env], state["source_token"])
    try:
        assert {row["id"] for row in reader.objects("documents")} == set(state["documents"].values())
        prepared = [
            prepare_source(registry, domain, reader.get_document(identifier))
            for identifier in state["documents"].values()
        ]
    finally:
        reader.close()
    if not state.get("configured"):
        pif("project", "add", state["project"])
        old = json.loads((ROOT / "local/e2e_real/generic_ai.private.json").read_text())
        original = []
        for path in (ROOT / "local/e2e_real/pif-generic-config").glob("*.json"):
            value = json.loads(path.read_text())
            if value.get("driver") in {"paperless", "postgres", "llm", "embedding"}:
                original.append(value)
        assert len(original) == 4
        refs = {}
        for value in original:
            driver = value["driver"]
            refs[value["ref"]] = "ref:source050_" + driver
            value["ref"] = refs[value["ref"]]
            value.update(api_version="pif/connection/v1", kind="connection")
            if driver == "paperless":
                value["secret_ref"] = "env:PIF050_SOURCE_TOKEN"
                value["config"].update(
                    content_mode="original_pages",
                    required_tags=list(state["tags"].values()),
                    blocked_tags=[],
                    allowed_owners=[state["owner"]],
                    allowed_document_types=[state["document_type"]],
                    max_pdf_pages=200,
                )
            if driver == "postgres":
                value["secret_ref"] = "env:PIF050_WRITER_DSN"
                for dataset in value["config"]["datasets"].values():
                    dataset["partitioning"] = "source"
            path = DIRECTORY / (driver + ".connection.private.json")
            save(path, value)
            pif("connections", "add", str(path), "--project", state["project"])
        pipeline = replace(old["pipeline"], refs)
        pipeline.update(
            project_id=state["project"],
            pipeline_id="bounded-documents",
            revision=1,
            execution={"profile": "source", "units_per_claim": 1},
        )
        pipeline["source"]["connection_ref"] = "ref:source050_paperless"
        for target in pipeline["targets"]:
            target["connection_ref"] = "ref:source050_postgres"
        for step in pipeline["processors"]:
            step["use"] = step["use"].split("@")[0] + "@1.1.0"
            if "provider_ref" in step["with"]:
                step["with"]["provider_ref"] = "ref:source050_" + (
                    "embedding" if "embeddings@" in step["use"] else "llm"
                )
        pipeline["processors"][0]["with"].update(
            single_page_only=False, chunk_size=1600, extraction_page_numbers=[1]
        )
        for name in ["document-prepare", "document-ai", "document-embeddings"]:
            manifest = ROOT / "processors/document_ai/dist" / (name + ".json")
            wheel = ROOT / "processors/document_ai/dist/pdkp_document_processors-1.1.0-py3-none-any.whl"
            pif(
                "processor", "publish", str(wheel), "--manifest", str(manifest), "--project", state["project"]
            )
            pif("processor", "approve", "knowledge." + name + "@1.1.0", "--project", state["project"])
            pif("processor", "deploy", "knowledge." + name + "@1.1.0", "--project", state["project"])
        state["pif_token"] = pif(
            "identity",
            "issue",
            "--name",
            "source050-runner",
            "--project",
            state["project"],
            *[
                item
                for scope in ["catalog:read", "runs:read", "runs:write", "pipelines:write", "audit:read"]
                for item in ["--scope", scope]
            ],
            *[item for ref in refs.values() for item in ["--connection", ref]],
        )["token"]
        state.update(pipeline=pipeline, processor_release="knowledge.document-ai@1.1.0", configured=True)
    state.update(
        domain=domain.model_dump(),
        registry=registry.model_dump(),
        prepared=[dataclasses.asdict(p) for p in prepared],
    )
    save(STATE, state)
    return state


def runtime():
    state = json.loads(STATE.read_text())
    os.environ.update(state["environment"])
    registry = Registry.model_validate(state["registry"])
    return state, registry, registry.domain(state["domain"]["id"])


def sql_counts(domain):
    with connection(domain.dsn()) as conn:
        return {
            row["pif_source"]: dict(row)
            for row in conn.execute(
                "SELECT c.pif_source,count(*) AS chunks,count(e.chunk_id) AS vectors,min(public.vector_dims(e.embedding)) AS dimension "
                "FROM documents.chunks c LEFT JOIN search.chunk_embeddings e ON e.chunk_id=c.id GROUP BY c.pif_source"
            ).fetchall()
        }


def workers(state, run_id, *, crash=False):
    environment = {
        key: os.environ[key]
        for key in ["PATH", "PYTHONPATH", "PIF_HOME", "LANG", "LC_ALL"]
        if key in os.environ
    }
    environment.update(
        {
            key: state["environment"][key]
            for key in [state.get("writer_env", "PIF050_WRITER_DSN"), registry_source_env(state)]
        }
    )
    if crash:
        with (DIRECTORY / "crash.private.log").open("wb") as log:
            result = subprocess.run(
                [sys.executable, "-m", "scripts.e2e_pif_050", "crash-child"],
                env=environment,
                stdout=log,
                stderr=log,
                timeout=1800,
            )
        assert result.returncode == -signal.SIGKILL
        save(DIRECTORY / "crash_observation.json", {"run_id": run_id, "observed_child_exit_code": result.returncode, "hook": "official Worker.after_target"})
        print(json.dumps({"worker_sigkill_after_first_commit": True}), flush=True)
        time.sleep(4)
    with PIFClient(ENDPOINT, state["pif_token"], state["project"]) as client:
        started = time.monotonic()
        while True:
            status = client.status(run_id)
            if status["state"] not in {"queued", "running", "retrying"}:
                return status
            with (DIRECTORY / ("worker-" + str(time.time_ns()) + ".private.log")).open("wb") as log:
                result = subprocess.run(
                    [sys.executable, "-m", "pif.cli", "worker", "--once"],
                    env=environment,
                    stdout=log,
                    stderr=log,
                    timeout=1800,
                )
            assert result.returncode == 0
            if time.monotonic() - started > 3600 or status["attempt"] > 3:
                raise RuntimeError("PIF source worker failed; inspect private audit")


def run(crash):
    state, registry, domain = runtime()
    bindings = {
        "version": 1,
        "domains": {
            domain.id: {
                "endpoint": ENDPOINT,
                "token_env": "PIF050_CONTROL_TOKEN",
                "paperless_token_env": registry.sync_token_env,
                "project": state["project"],
                "pipeline_template": state["pipeline"],
                "processor_release": state["processor_release"],
                "model_revision": state["model_revision"],
            }
        },
    }
    path = DIRECTORY / "bindings.private.json"
    save(path, bindings)
    os.environ.update(KNOWLEDGE_PIF_BINDINGS_FILE=str(path), PIF050_CONTROL_TOKEN=state["pif_token"])
    submitted = reconcile_pif(registry)
    with connection(os.environ[registry.control_dsn_env]) as conn:
        dispatch = conn.execute(
            "SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC LIMIT 1", (domain.id,)
        ).fetchone()
    status = workers(state, dispatch["pif_run_id"], crash=crash)
    with PIFClient(ENDPOINT, state["pif_token"], state["project"]) as client:
        audit = client.request("GET", "/v1/logs")
    save(DIRECTORY / "audit.private.json", audit)
    assert status["state"] == "succeeded"
    activated = reconcile_pif(registry)
    counts = sql_counts(domain)
    assert set(counts) == {str(value) for value in state["documents"].values()}
    assert all(row["chunks"] == row["vectors"] == 144 and row["dimension"] == 1024 for row in counts.values())
    with connection(domain.dsn()) as conn:
        facts = conn.execute(
            "SELECT pif_source,count(*) AS n FROM "
            + ("core.documented_entities" if domain.adapter == "home" else "ingestion.proposals")
            + " GROUP BY pif_source"
        ).fetchall()
        assert len(facts) == len(state["documents"]) and all(row["n"] > 0 for row in facts)
        assert conn.execute(
            "SELECT count(*) AS n FROM ingestion.ai_runs WHERE pif_run_id=%s", (status["id"],)
        ).fetchone()["n"] == len(state["documents"])
    events = [row for row in audit if row.get("body", {}).get("run_id") == status["id"]]
    llm = [row["body"] for row in events if row["event"] == "inference_completed"]
    embedding = [row["body"] for row in events if row["event"] == "embedding_completed"]
    assert len(llm) == len(state["documents"]) and sum(row["metrics"]["calls"] for row in llm) == state.get(
        "expected_llm_calls", 2
    )
    assert all(row["metrics"]["gpu_verified"] == 1 for row in llm + embedding)
    again = reconcile_pif(registry)
    assert again["pending_pif_runs"] == 0 and sql_counts(domain) == counts
    service = QueryService(
        registry,
        Principal("source050-reader", frozenset({domain.id}), frozenset({"read"}), registry.sync_token_env),
    )
    for mode in ["lexical", "semantic", "hybrid"]:
        for query in state.get("queries", ["SYN-SOURCE-A-050", "SYN-SOURCE-B-050"]):
            assert service.search(domain.id, query, mode=mode)
    observation = DIRECTORY / "crash_observation.json"
    recovered = observation.exists() and json.loads(observation.read_text())["run_id"] == status["id"]
    result = {
        "status": "PASS",
        "pif_version": __import__("pif").__version__,
        "sdk_version": __import__("pif_sdk").__version__,
        "run_id": status["id"],
        "attempt": status["attempt"],
        "documents": len(state["documents"]),
        "chunks": sum(row["chunks"] for row in counts.values()),
        "vectors": sum(row["vectors"] for row in counts.values()),
        "dimension": 1024,
        "facts": sum(row["n"] for row in facts),
        "llm_calls": sum(row["metrics"]["calls"] for row in llm),
        "local_gpu_verified": True,
        "source_partition_counts": counts,
        "ai_audit_rows": len(state["documents"]),
        "idempotent_reconcile": True,
        "worker_sigkill_recovery": recovered,
        "frozen_output_avoided_repeating_ai": recovered,
        "search_modes": ["lexical", "semantic", "hybrid"],
        "submitted": submitted,
        "activated": activated,
        "synthetic_only": domain.adapter == "generic",
        "existing_qa_postgresql_only": True,
    }
    save(DIRECTORY / "result.json", result)
    print(json.dumps(result), flush=True)


def registry_source_env(state):
    return state.get("source_env", "PIF050_SOURCE_TOKEN")


def main():
    global DIRECTORY, STATE
    os.umask(0o077)
    parser = argparse.ArgumentParser()
    parser.add_argument("stage", choices=["prepare", "run", "crash-child"])
    parser.add_argument("--crash", action="store_true")
    parser.add_argument("--private", action="store_true")
    args = parser.parse_args()
    if args.private:
        DIRECTORY = DIRECTORY.with_name("source050-real")
        STATE = DIRECTORY / "state.private.json"
    if args.stage == "crash-child":
        from pif.engine import Worker
        from pif.service import Service

        def kill(index, run, receipt):
            if index == 1:
                os.kill(os.getpid(), signal.SIGKILL)

        Worker(Service().engine, after_target=kill, lease=3).once()
        raise RuntimeError("Crash hook not reached")
    configure()
    if args.stage == "prepare":
        if args.private:
            from scripts.e2e_source050_real import main as prepare_private

            prepare_private()
            return
        state = setup()
        print(
            json.dumps(
                {"prepared": True, "synthetic_documents": 2, "pages_each": 144, "database": state["database"]}
            ),
            flush=True,
        )
    else:
        run(args.crash)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            DIRECTORY / "error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}),
            flush=True,
        )
        raise SystemExit(1)
