"""Real HTTP/SQL human-review regression on the PIF synthetic domain only."""

import hashlib
import json
import os
import secrets
import threading
import time

import httpx
import uvicorn
from psycopg import sql

from knowledge.adapters import adapter
from knowledge.api import create_app
from knowledge.config import Domain, Registry
from knowledge.db import connection, migrate
from scripts.e2e_pif_prepare import STATE, save
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.umask(0o077)
    state = json.loads(STATE.read_text())
    assert state["database"].startswith("e2e_pif_home_")
    os.environ.update(state["environment"])
    os.environ.update(json.loads((ROOT / "local/paperless.lab.json").read_text()))
    registry = Registry.model_validate(state["registry"])
    domain = Domain.model_validate(state["domain"])
    migrate(domain.dsn(True), domain.database, adapter(domain.adapter).migrations())
    with connection(domain.dsn(True)) as conn:
        conn.execute(
            sql.SQL("GRANT SELECT,INSERT ON ingestion.documentary_reviews TO {}").format(
                sql.Identifier(state["roles"]["runtime"])
            )
        )
    tokens = {name: secrets.token_urlsafe(36) for name in ["reviewer", "reader", "outsider"]}
    identities = []
    for name, token in tokens.items():
        identities.append(
            {
                "id": "pif-synthetic-" + name,
                "domains": [domain.id] if name != "outsider" else ["sample"],
                "scopes": ["read", "review"] if name == "reviewer" else ["read"],
                "paperless_token_env": "PAPERLESS_READER_TOKEN",
                "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                "expires_at": "2027-01-01T00:00:00Z",
            }
        )
    identity_file = ROOT / "local/e2e_real/review_identities.private.json"
    save(identity_file, {"identities": identities})
    os.environ["KNOWLEDGE_IDENTITIES_FILE"] = str(identity_file)
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(registry), host="127.0.0.1", port=18192, log_level="critical", access_log=False
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started
    result = {"synthetic_only": True}
    try:
        with httpx.Client(base_url="http://127.0.0.1:18192", trust_env=False, timeout=30) as client:
            base = f"/v1/domains/{domain.id}/documented-entities"
            def headers(name):
                return {"Authorization": "Bearer " + tokens[name]}
            assert client.get(base).status_code == 401
            rows = client.get(base, headers=headers("reviewer")).json()
            row = next(r for r in rows if r["documentary_status"] == "documented")
            body = {
                k: row[k]
                for k in ["record_type", "pif_project", "pif_pipeline", "pif_target", "extraction_run_id"]
            }
            body["decision"] = "documentary_confirmed"
            path = base + "/" + row["entity_id"] + "/review"
            assert client.post(path, json=body, headers=headers("reader")).status_code == 403
            assert client.post(path, json=body, headers=headers("outsider")).status_code == 403
            response = client.post(path, json=body, headers=headers("reviewer"))
            assert response.status_code == 200
            assert response.json()["verification"] == "documentary_decision_not_physical_confirmation"
            rows = client.get(base, headers=headers("reader")).json()
            reviewed = next(r for r in rows if r["entity_id"] == row["entity_id"])
            assert reviewed["human_decision"] == "documentary_confirmed"
            assert reviewed["validation_state"] == "proposed"  # PIF immutable output
            stale_body = {**body, "extraction_run_id": "superseded-synthetic-run"}
            assert client.post(path, json=stale_body, headers=headers("reviewer")).status_code == 403
            with connection(domain.dsn()) as conn:
                source = conn.execute(
                    "SELECT * FROM documents.sources WHERE id=%s", (row["source_id"],)
                ).fetchone()
                conn.execute(
                    "UPDATE documents.sources SET activation_run_id='new-synthetic-run' WHERE id=%s",
                    (row["source_id"],),
                )
            try:
                assert client.get(base, headers=headers("reader")).json() == []
                assert client.post(path, json=body, headers=headers("reviewer")).status_code == 403
            finally:
                with connection(domain.dsn()) as conn:
                    conn.execute(
                        "UPDATE documents.sources SET activation_run_id=%s WHERE id=%s",
                        (source["activation_run_id"], row["source_id"]),
                    )
            with connection(domain.dsn()) as conn:
                proof = conn.execute(
                    "SELECT count(*) AS n FROM ingestion.documentary_reviews WHERE entity_id=%s AND decision='documentary_confirmed'",
                    (row["entity_id"],),
                ).fetchone()
                assert proof["n"] > 0
            result.update(
                auth=True,
                scopes=True,
                human_review=True,
                sql_verified=True,
                stale_run_denied=True,
                source_gate=True,
                physical_confirmation=False,
            )
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    save(ROOT / "local/e2e_real/documentary_review.private.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
