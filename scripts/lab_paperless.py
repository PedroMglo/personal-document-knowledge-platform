"""Real public-API setup/import for the disposable Paperless; no private DB access."""

import json
import os
import secrets
import time

import httpx
import yaml

from scripts.lab_env import ROOT
from scripts.qa_guard import require_legacy_archive_available
from scripts.synthetic_documents import generate

BASE = "http://127.0.0.1:18080"


def require_synthetic_archive(documents):
    allowed = {"Acceptance synthetic " + name for name in ["home", "scan", "sample", "sensitive"]}
    if any(document.get("title") not in allowed for document in documents):
        raise RuntimeError(
            "Fixture bootstrap refused: this archive contains other documents. "
            "Use normal import and existing identities; do not reset fixture accounts."
        )


def setup():
    require_legacy_archive_available(ROOT)
    client = httpx.Client(
        base_url=BASE, timeout=30, trust_env=False, headers={"Accept": "application/json; version=10"}
    )
    token_path = ROOT / "local/paperless.lab.json"
    if token_path.exists():
        if token_path.stat().st_mode & 0o077:
            raise RuntimeError("Existing Paperless credentials require mode 0600")
        admin_token = json.loads(token_path.read_text())["PAPERLESS_ADMIN_TOKEN"]
    else:
        password = os.environ.get("PDKP_LAB_ADMIN_BOOTSTRAP_PASSWORD")
        if not password:
            raise RuntimeError("Set the private bootstrap password locally; no default password is used")
        response = client.post("/api/token/", json={"username": "labadmin", "password": password})
        response.raise_for_status()
        admin_token = response.json()["token"]
    client.headers["Authorization"] = "Token " + admin_token
    # Check every page before any account, token, taxonomy or document mutation.
    response = client.get("/api/documents/?page_size=100")
    response.raise_for_status()
    while True:
        page = response.json()
        require_synthetic_archive(page["results"])
        if not page.get("next"):
            break
        response = client.get(page["next"])
        response.raise_for_status()
    tokens = {"PAPERLESS_ADMIN_TOKEN": admin_token}
    user_ids = {}
    users = client.get("/api/users/").json()["results"]
    admin_id = next(u["id"] for u in users if u["username"] == "labadmin")
    for name, token_env in [
        ("kb-sync", "PAPERLESS_SYNC_TOKEN"),
        ("kb-reader", "PAPERLESS_READER_TOKEN"),
        ("kb-outsider", "PAPERLESS_OUTSIDER_TOKEN"),
    ]:
        password = "Synthetic-Lab-Only-" + secrets.token_urlsafe(24)
        payload = {
            "username": name,
            "password": password,
            "is_staff": False,
            "is_superuser": False,
            "is_active": True,
            "user_permissions": ["view_document", "view_tag"],
        }
        existing = next((u for u in users if u["username"] == name), None)
        r = (
            client.patch(f"/api/users/{existing['id']}/", json=payload)
            if existing
            else client.post("/api/users/", json=payload)
        )
        r.raise_for_status()
        user_ids[name] = r.json()["id"]
        r = client.post("/api/token/", json={"username": name, "password": password})
        r.raise_for_status()
        tokens[token_env] = r.json()["token"]
    token_path.write_text(json.dumps(tokens))
    token_path.chmod(0o600)
    tag_ids = {t["name"]: t["id"] for t in client.get("/api/tags/?page_size=100").json()["results"]}
    for name in ["KB/Casa", "KB/Sintetico", "Indexacao/Aprovada", "Rever/Indexacao", "Sensivel/Restrito"]:
        if name not in tag_ids:
            r = client.post("/api/tags/", json={"name": name, "owner": None, "matching_algorithm": 0})
            r.raise_for_status()
            tag_ids[name] = r.json()["id"]
    for name in ["Manual", "Garantia", "Fatura", "Contrato"]:
        types = client.get("/api/document_types/").json()["results"]
        if not any(t["name"] == name for t in types):
            client.post(
                "/api/document_types/", json={"name": name, "owner": None, "matching_algorithm": 0}
            ).raise_for_status()
    from knowledge.paperless import Paperless
    from knowledge.paperless_admin import taxonomy

    setup_client = Paperless(BASE, admin_token)
    try:
        taxonomy(setup_client, admin_id, ["KB/Casa", "KB/Sintetico"], apply=True)
    finally:
        setup_client.close()
    directory = generate(ROOT / "local/fixtures")
    current = client.get("/api/documents/?page_size=100").json()["results"]
    documents = {}
    for fixture, filename, tags in [
        ("home", "home.pdf", ["KB/Casa", "Indexacao/Aprovada"]),
        ("scan", "portuguese-scan.pdf", ["KB/Casa", "Indexacao/Aprovada"]),
        ("sample", "sample.pdf", ["KB/Sintetico", "Indexacao/Aprovada"]),
        ("sensitive", "sensitive.pdf", ["KB/Casa", "Indexacao/Aprovada", "Sensivel/Restrito"]),
    ]:
        title = "Acceptance synthetic " + fixture
        found = next((d for d in current if d["title"] == title), None)
        if found:
            doc_id = found["id"]
        else:
            with (directory / filename).open("rb") as stream:
                r = client.post(
                    "/api/documents/post_document/",
                    data={"title": title},
                    files={"document": (filename, stream, "application/pdf")},
                )
            r.raise_for_status()
            task_id = r.json()
            doc_id = None
            for _ in range(180):
                r = client.get("/api/tasks/", params={"task_id": task_id})
                r.raise_for_status()
                items = r.json().get("results", [])
                if items and items[0].get("status", "").lower() == "failure":
                    raise RuntimeError("Synthetic document consumption failed: inspect private task result")
                if items and items[0].get("status", "").lower() == "success":
                    task = items[0]
                    doc_id = (task.get("result_data") or {}).get("document_id") or task.get("document_id")
                    if not doc_id:
                        matches = client.get("/api/documents/", params={"title__iexact": title}).json()[
                            "results"
                        ]
                        doc_id = next(d["id"] for d in matches if d["title"] == title)
                    break
                time.sleep(1)
            if not doc_id:
                raise RuntimeError("OCR task exceeded 180 seconds")
        # Original owner is the synthetic human. A model-level view permission
        # never replaces this object grant.
        r = client.patch(
            f"/api/documents/{doc_id}/",
            json={
                "owner": admin_id,
                "document_type": next(
                    t["id"]
                    for t in client.get("/api/document_types/").json()["results"]
                    if t["name"]
                    == {"home": "Manual", "scan": "Garantia", "sample": "Manual", "sensitive": "Contrato"}[
                        fixture
                    ]
                ),
                "tags": [tag_ids[t] for t in tags],
                "set_permissions": {
                    "view": {"users": [user_ids["kb-sync"], user_ids["kb-reader"]], "groups": []},
                    "change": {"users": [], "groups": []},
                },
            },
        )
        r.raise_for_status()
        documents[fixture] = doc_id
    result = {"documents": documents, "users": user_ids, "tags": tag_ids, "base": BASE}
    (ROOT / "local/paperless-fixtures.json").write_text(json.dumps(result, indent=2))
    config_path = ROOT / "local/domains.lab.yaml"
    config = yaml.safe_load(config_path.read_text())
    for domain in config["domains"]:
        if domain["route"]["approved_owner_ids"] != [admin_id]:
            domain["route"]["approved_owner_ids"] = [admin_id]
            domain["route_revision"] += 1
    config_path.write_text(yaml.safe_dump(config, allow_unicode=True))
    from knowledge.catalogue import register_domains
    from knowledge.config import Registry
    from scripts.lab_env import configure

    configure()
    register_domains(Registry.load())
    scan = client.get(f"/api/documents/{documents['scan']}/").json()["content"]
    assert "FORNO-PT-80" in scan and "elétric" in scan.lower(), scan
    print(
        json.dumps(
            {
                "server_version": r.headers.get("X-Version"),
                "documents": documents,
                "portuguese_ocr_verified": True,
                "scan_text_characters": len(scan),
            }
        )
    )
    client.close()
    return result


if __name__ == "__main__":
    setup()
