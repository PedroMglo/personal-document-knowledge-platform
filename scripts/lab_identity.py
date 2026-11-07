"""Generate private synthetic API identities, without printing tokens."""

import hashlib
import json
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
local = root / "local"
local.mkdir(exist_ok=True)
credentials = {}
identities = []
for name, domains, scopes in [
    ("reviewer", ["home", "sample"], ["read", "write", "review", "admin"]),
    ("home-reader", ["home"], ["read"]),
    ("sample-reader", ["sample"], ["read"]),
]:
    token = secrets.token_urlsafe(40)
    credentials[name] = token
    identities.append(
        {
            "id": name,
            "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
            "domains": domains,
            "scopes": scopes,
            "expires_at": "2026-12-31T23:59:59Z",
            "paperless_token_env": "PAPERLESS_READER_TOKEN",
        }
    )
for name, data in [
    ("identities.lab.json", {"identities": identities}),
    ("credentials.lab.json", credentials),
]:
    p = local / name
    p.write_text(json.dumps(data))
    p.chmod(0o600)
print("Private synthetic identities created under local/ (0600)")
