"""Prepare fresh least-privilege production identities using native Paperless APIs.

Does not share or approve existing documents, reset existing accounts, start
services, execute PIF or change network policy. All credentials remain private.
"""

import hashlib
import json
import os
import secrets
import shutil
from datetime import datetime, timedelta, timezone

import httpx
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge.config import Registry
from knowledge.paperless import Paperless
from knowledge.paperless_admin import taxonomy
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY, STATE

ACCOUNTS = {
    "owner": ("pdkp-prod-query-owner", ["index"]),
    "home": ("pdkp-prod-query-home", ["home"]),
    "personal": ("pdkp-prod-query-personal", ["personal"]),
    "sync": ("pdkp-prod-sync", ["index"]),
}
GROUPS = {"index": "PDKP / Indexacao", "home": "PDKP / Casa", "personal": "PDKP / Conhecimento"}


def main():
    os.umask(0o077)
    deployment = DIRECTORY / "application-deployment.private.json"
    if deployment.exists() and json.loads(deployment.read_text()).get("status") == "PASS":
        # Bootstrap is not a credentials rotation or a live configuration update.
        # Rewriting these bind-mounted files would also undo approved HTTPS URLs.
        print(json.dumps({"status": "ALREADY_DEPLOYED", "configuration_changed": False}))
        return
    cutover = json.loads((DIRECTORY / "paperless-cutover.private.json").read_text())
    assert cutover["status"] == "PASS"
    state_path = DIRECTORY / "app-preparation.private.json"
    if state_path.exists():
        state = json.loads(state_path.read_text())
    else:
        state = {"passwords": {key: secrets.token_urlsafe(48) for key in ACCOUNTS},
                 "accounts": {}, "groups": {}, "new_document_shares": 0,
                 "knowledge_tokens": {key: secrets.token_urlsafe(48) for key in ["owner", "home", "personal"]}}
        save(state_path, state)
    registry = Registry.load(DIRECTORY / "reviewed-plan-20261102/domains.yaml")
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    base = "http://127.0.0.1:18080"
    admin = Paperless(base, tokens["PAPERLESS_ADMIN_TOKEN"])
    try:
        users = {row["username"]: row for row in admin.objects("users")}
        groups = {row["name"]: row for row in admin.objects("groups")}
        for key, name in GROUPS.items():
            if key not in state["groups"]:
                assert name not in groups, "Refuse to adopt an existing untracked group"
                state["groups"][key] = admin.request("POST", "api/groups/", json={"name": name, "permissions": []})["id"]
                save(state_path, state)
        for key, (name, memberships) in ACCOUNTS.items():
            if key not in state["accounts"]:
                assert name not in users, "Refuse to reset an existing account"
                row = admin.request("POST", "api/users/", json={
                    "username": name, "password": state["passwords"][key], "is_active": True,
                    "is_staff": False, "is_superuser": False,
                    "user_permissions": ["view_document", "view_tag"],
                    "groups": [state["groups"][g] for g in memberships],
                })
                state["accounts"][key] = {"id": row["id"]}
                save(state_path, state)
            with httpx.Client(base_url=base, trust_env=False, follow_redirects=False, timeout=30) as client:
                response = client.post("/api/token/", json={"username": name, "password": state["passwords"][key]})
                response.raise_for_status()
                token = response.json()["token"]
                state["accounts"][key]["token"] = token
                for item in json.loads((ROOT / "local/e2e_real/restore_drill_v4/state.private.json").read_text())["original_hashes"].values():
                    response = client.get(f"/api/documents/{item['id']}/", headers={"Authorization": "Token " + token})
                    assert response.status_code in {403, 404}, "New service identity must not inherit private documents"
            save(state_path, state)
        # Taxonomy/config only: never grants access or removes a review/sensitive tag.
        owner_ids = registry.domain("home").route.approved_owner_ids
        assert len(owner_ids) == 1
        taxonomy(admin, owner_ids[0], ["KB/Casa", "KB/Conhecimento"], apply=True, archive_generation="always")
    finally:
        admin.close()
    database = json.loads(STATE.read_text())
    runtime = {}
    for key in [registry.control_dsn_env, *[domain.dsn_env for domain in registry.domains]]:
        params = conninfo_to_dict(database["environment"][key])
        role = params["user"]
        for field, filename in [("sslrootcert", "ca.crt"), ("sslcert", "tls.crt"), ("sslkey", "tls.key")]:
            params[field] = "/run/postgres-tls/" + role + "/" + filename
        runtime[key] = make_conninfo(**params)
    runtime.update(PAPERLESS_API_BASE=base, PAPERLESS_PUBLIC_URL="http://localhost:18080",
                   KNOWLEDGE_OLLAMA_BASE="http://127.0.0.1:11435")
    api_runtime = dict(runtime)
    for key in ["owner", "home", "personal"]:
        api_runtime["PAPERLESS_QUERY_" + key.upper() + "_TOKEN"] = state["accounts"][key]["token"]
    save(DIRECTORY / "api.runtime.json", api_runtime)
    save(DIRECTORY / "mcp.runtime.json", {"KNOWLEDGE_API_BASE": "http://127.0.0.1:18081"})
    sync_runtime = dict(runtime, PAPERLESS_SYNC_TOKEN=state["accounts"]["sync"]["token"])
    save(DIRECTORY / "sync.runtime.json", sync_runtime)
    shutil.copyfile(DIRECTORY / "reviewed-plan-20261102/domains.yaml", DIRECTORY / "domains.yaml")
    (DIRECTORY / "domains.yaml").chmod(0o600)
    expiry = (datetime.now(timezone.utc) + timedelta(days=365)).isoformat()
    identities = []
    for key in ["owner", "home", "personal"]:
        identities.append({"id": "production-" + key,
            "token_sha256": hashlib.sha256(state["knowledge_tokens"][key].encode()).hexdigest(),
            "domains": ["home", "personal"] if key == "owner" else [key],
            "scopes": ["read", "write", "review", "admin"] if key == "owner" else ["read"],
            "expires_at": expiry, "paperless_token_env": "PAPERLESS_QUERY_" + key.upper() + "_TOKEN"})
    save(DIRECTORY / "identities.json", {"identities": identities})
    save(DIRECTORY / "credentials.private.json", state["knowledge_tokens"])
    state.update(status="PREPARED", original_private_documents_denied=True,
                 reconciler_enabled=False, pif_binding="PENDING_OWNER_CONFIRMATION",
                 tokens_expire_at=expiry, existing_human_passwords_changed=False)
    save(state_path, state)
    print(json.dumps({"status": "PREPARED", "new_service_accounts": len(ACCOUNTS),
        "new_groups": len(GROUPS), "new_document_shares": 0,
        "private_originals_denied": True, "runtime_has_no_migrator": True,
        "mcp_has_no_database_credentials": True, "reconciler_enabled": False}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "app-preparation-error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
