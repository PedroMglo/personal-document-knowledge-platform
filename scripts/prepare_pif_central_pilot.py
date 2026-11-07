"""Prepare two bounded synthetic sources for the authorized central PIF pilot.

Uses the existing restored Paperless (18090) and QA PostgreSQL (55439). Only
new accounts, documents, roles and databases are created, with durable intents.
No PIF registry/engine, production data or original document is modified.
"""

import copy
import hashlib
import io
import json
import os
import secrets
import time
from contextlib import closing
from uuid import uuid4

import httpx
import yaml
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless
from knowledge.sync import register_domains
from scripts.e2e_model_document import provision
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT, configure

DIRECTORY = ROOT / "local/production/central-pilot-20261104"
STATE = DIRECTORY / "state.private.json"
BASE = "http://127.0.0.1:18090"
LINES = {
    "home": [
        "Ficha técnica SINTÉTICA. Habitação de ensaio, sem morada real.",
        "A cozinha tem área de 14 m2.",
        "Pavimento da cozinha: cerâmica, referência SYN-K240.",
        "A sala tem área de 24 m2 e pavimento de madeira carvalho.",
        "Equipamento documentado para AQS: bomba de calor Nova240.",
        "Fabricante da bomba de calor: Fábrica Sintética.",
        "Ar condicionado documentado: modelo Boreal720.",
        "Isolamento das paredes: XPS com espessura de 60 mm.",
        "Classe energética documentada: A.",
        "Conservação: limpar os filtros do ar condicionado mensalmente.",
        "Nenhum equipamento foi confirmado fisicamente.",
    ],
    "personal": [
        "Manual SINTÉTICO de um telescópio de ensaio.",
        "Fabricante: Ótica Sintética. Modelo: AstroQ720.",
        "Abertura da objetiva: 80 mm. Distância focal: 400 mm.",
        "Guardar o telescópio em local seco após utilização.",
        "Limpar a lente apenas com pano de microfibras.",
        "Não existe informação sobre número de série neste documento.",
    ],
}


def fixture(kind, suffix):
    image = Image.new("RGB", (1654, 2339), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("/usr/share/fonts/liberation-sans-fonts/LiberationSans-Regular.ttf", 33)
    for index, text in enumerate([*LINES[kind], "Identificador do ensaio: " + suffix]):
        draw.text((85, 160 + index * 115), text, fill="black", font=font)
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(595.28, 841.89), invariant=1)
    pdf.drawImage(ImageReader(image), 0, 0, width=595.28, height=841.89)
    pdf.save()
    return output.getvalue()


def main():
    os.umask(0o077)
    configure()
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    if (DIRECTORY / "handoff.private.json").exists():
        print(json.dumps({"status": "ALREADY_PREPARED", "sources_or_databases_changed": False}))
        return
    if STATE.exists():
        state = json.loads(STATE.read_text())
    else:
        state = {"suffix": uuid4().hex[:8], "domains": {}}
        save(STATE, state)
    values = json.loads((ROOT / "local/paperless.lab.json").read_text())
    registry = Registry.load(ROOT / "local/production/domains.yaml")
    injection = ROOT / "local/production/pif-injection-20261104"
    with httpx.Client(base_url=BASE, headers={"Authorization": "Token " + values["PAPERLESS_ADMIN_TOKEN"],
                                            "Accept": "application/json; version=10"},
                      trust_env=False, follow_redirects=False, timeout=60) as archive:
        def request(method, path, **kwargs):
            response = archive.request(method, path, **kwargs)
            response.raise_for_status()
            return response.json()

        users = request("GET", "/api/users/?page_size=100")["results"]
        owner = next(row["id"] for row in users if row["username"] == "labadmin")
        doctype = next(row["id"] for row in request("GET", "/api/document_types/?page_size=100")["results"]
                       if row["name"] == "Manual")
        for kind in ["home", "personal"]:
            if kind not in state["domains"]:
                suffix = state["suffix"]
                database = "e2e_central_" + kind + "_" + suffix
                roles = {name: database + "_" + name for name in ["owner", "runtime", "writer"]}
                passwords = {name: secrets.token_urlsafe(40) for name in roles}
                prefix = "CENTRAL008_" + kind.upper()
                env = {prefix + "_" + name.upper() + "_DSN":
                       f"postgresql://{roles[name]}:{passwords[name]}@127.0.0.1:55439/{database}" for name in roles}
                current = {"state_path": str(DIRECTORY / (kind + ".state.private.json")),
                           "database": database, "roles": roles, "passwords": passwords,
                           "environment": env, "prefix": prefix,
                           "username": "kb-central008-" + kind + "-" + suffix,
                           "password": secrets.token_urlsafe(40),
                           "project": "knowledge.qa008." + kind + "." + suffix,
                           "tag_name": "KB/Pilot008/" + kind + "/" + suffix}
                state["domains"][kind] = current
                save(STATE, state)
            current = state["domains"][kind]
            if "source_token" not in current:
                matches = [row for row in users if row["username"] == current["username"]]
                assert not matches, "A user creation with incomplete receipt needs operator reconciliation"
                user = request("POST", "/api/users/", json={"username": current["username"],
                    "password": current["password"], "is_staff": False, "is_superuser": False,
                    "is_active": True, "user_permissions": ["view_document", "view_tag", "view_documenttype"]})
                current.update(source_user=user["id"], source_token=request("POST", "/api/token/",
                    json={"username": current["username"], "password": current["password"]})["token"])
                save(STATE, state)
            if "tag_id" not in current:
                current["tag_id"] = request("POST", "/api/tags/", json={"name": current["tag_name"],
                    "owner": owner, "matching_algorithm": 0,
                    "set_permissions": {"view": {"users": [current["source_user"]], "groups": []}}})["id"]
                save(STATE, state)
            if "document_id" not in current:
                if "task_id" not in current:
                    body = fixture(kind, state["suffix"])
                    current["original_sha256"] = hashlib.sha256(body).hexdigest()
                    current["task_id"] = request("POST", "/api/documents/post_document/",
                        data={"title": "Acceptance synthetic central008 " + kind + " " + state["suffix"]},
                        files={"document": (kind + ".pdf", body, "application/pdf")})
                    save(STATE, state)
                for _ in range(300):
                    tasks = request("GET", "/api/tasks/", params={"task_id": current["task_id"]})["results"]
                    if tasks and tasks[0]["status"] in {"success", "failure"}:
                        save(DIRECTORY / (kind + ".task.private.json"), tasks[0])
                        assert tasks[0]["status"] == "success", "OCR fixture failed; inspect private task receipt"
                        rows = request("GET", "/api/documents/", params={"title__iexact":
                            "Acceptance synthetic central008 " + kind + " " + state["suffix"]})["results"]
                        assert len(rows) == 1, "The successful task must resolve to exactly its synthetic document"
                        current["document_id"] = int(rows[0]["id"])
                        save(STATE, state)
                        break
                    time.sleep(1)
                else:
                    raise RuntimeError("Synthetic OCR remains pending; resume the same task")
            identifier = current["document_id"]
            if not current.get("permissions_set"):
                request("PATCH", f"/api/documents/{identifier}/", json={"owner": owner, "document_type": doctype,
                    "tags": [current["tag_id"]], "set_permissions": {
                        "view": {"users": [current["source_user"]], "groups": []},
                        "change": {"users": [], "groups": []}}})
                current["permissions_set"] = True
                save(STATE, state)
            with closing(Paperless(BASE, current["source_token"])) as source:
                assert {row["id"] for row in source.objects("documents")} == {identifier}
                document = source.get_document(identifier)
                assert document and document.content.strip() and document.raw["has_archive_version"] is True
                original = source.client.get(f"{BASE}/api/documents/{identifier}/download/?original=true")
                original.raise_for_status()
                assert hashlib.sha256(original.content).hexdigest() == current["original_sha256"]
            current["visible_sources"] = 1
            current["ocr_and_metadata_verified"] = True
            data = copy.deepcopy(registry.domain(kind).model_dump())
            prefix = current["prefix"]
            data.update(id=current["database"], database=current["database"],
                        dsn_env=prefix + "_RUNTIME_DSN", migration_dsn_env=prefix + "_OWNER_DSN")
            data["route"].update(require_all_tags=[current["tag_name"]], approval_tag=current["tag_name"],
                                 approved_owner_ids=[owner])
            current["domain"] = data
            current["environment"].update({prefix + "_SOURCE_TOKEN": current["source_token"],
                "PAPERLESS_API_BASE": BASE, "PAPERLESS_PUBLIC_URL": BASE,
                "KNOWLEDGE_OLLAMA_BASE": "http://127.0.0.1:11435"})
            os.environ.update(current["environment"])
            save(STATE, state)
            provision_path = DIRECTORY / (kind + ".state.private.json")
            if provision_path.exists():
                prior = json.loads(provision_path.read_text())
                assert prior["database"] == current["database"] and prior["roles"] == current["roles"]
                for key in ["created_roles", "database_created"]:
                    if key in prior:
                        current[key] = prior[key]
            save(provision_path, current)
            domain = Domain.model_validate(data)
            provision(current, domain)
            state["domains"][kind] = current
            save(STATE, state)
            registry_qa = Registry.load().model_copy(update={"domains": [domain], "sync_token_env": prefix + "_SOURCE_TOKEN"})
            with connection(os.environ[registry_qa.control_dsn_env]) as conn:
                active = conn.execute("SELECT configuration FROM domains WHERE enabled=true AND id<>%s", (domain.id,)).fetchall()
            register_domains(registry_qa.model_copy(update={"domains": [Domain.model_validate(row["configuration"]) for row in active] + [domain]}))
            save(DIRECTORY / (kind + ".registry.private.json"), registry_qa.model_dump())
            (DIRECTORY / (kind + ".domains.private.yaml")).write_text(yaml.safe_dump(registry_qa.model_dump()))
            connections = []
            for driver in ["paperless", "postgres", "llm", "embedding"]:
                value = json.loads((injection / (kind + "." + driver + ".connection.private.json")).read_text())
                value["ref"] = "ref:qa008_" + driver
                if driver == "paperless":
                    value["config"].update(url=BASE, required_tags=[current["tag_id"]], blocked_tags=[],
                                           allowed_owners=[owner], allowed_document_types=[doctype])
                    value["secret_ref"] = "env:" + prefix + "_SOURCE_TOKEN"
                elif driver == "postgres":
                    value["secret_ref"] = "env:" + prefix + "_WRITER_DSN"
                filename = kind + "." + driver + ".connection.private.json"
                save(DIRECTORY / filename, value)
                connections.append(filename)
            template = json.loads((ROOT / "contracts/pif-onboarding-v2" / (kind + ".pipeline.json")).read_text())
            refs = {"ref:knowledge_" + kind + "_" + driver + "_v1": "ref:qa008_" + driver
                    for driver in ["paperless", "postgres", "llm", "embedding"]}
            from scripts.e2e_model_document import replace

            template = replace(template, refs)
            template["project_id"] = current["project"]
            current["pipeline_template"] = template
            save(DIRECTORY / (kind + ".pipeline.private.json"), template)
            current["connection_files"] = connections
            current["before_counts"] = {"sources": 0, "chunks": 0, "embeddings": 0}
            save(STATE, state)
            print(json.dumps({"domain": kind, "visible_sources": 1, "ocr_and_archive_verified": True,
                              "database_provisioned": True, "pif_executed": False}), flush=True)
    worker_values = {current["prefix"] + "_" + name: value
                     for current in state["domains"].values()
                     for name, value in [("SOURCE_TOKEN", current["source_token"]),
                                         ("WRITER_DSN", current["environment"][current["prefix"] + "_WRITER_DSN"])]}
    save(DIRECTORY / "worker-values.private.json", worker_values)
    save(DIRECTORY / "handoff.private.json", {"status": "PREPARED_NOT_REGISTERED", "kind": "synthetic-central-pilot",
         "domains": {kind: {"project": current["project"], "connections": current["connection_files"],
                            "pipeline": kind + ".pipeline.private.json", "visible_sources": 1,
                            "targets": len(current["pipeline_template"]["targets"])} for kind, current in state["domains"].items()},
         "worker_values": "worker-values.private.json", "production_data_modified": False})


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "error.private.json", {"error_type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
