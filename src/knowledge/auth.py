from __future__ import annotations

import hashlib
import hmac
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class Denied(PermissionError):
    pass


@dataclass(frozen=True)
class Principal:
    id: str
    domains: frozenset[str]
    scopes: frozenset[str]
    paperless_token_env: str

    def require(self, domain: str, scope: str = "read"):
        if domain not in self.domains or scope not in self.scopes:
            raise Denied("Domain or scope not authorized")


def authenticate(token: str) -> Principal:
    if len(token) < 24 or len(token) > 512:
        raise Denied("Invalid credentials")
    path = Path(os.environ["KNOWLEDGE_IDENTITIES_FILE"])
    if path.stat().st_mode & 0o077:
        raise Denied("Identity file must have mode 0600")
    digest = hashlib.sha256(token.encode()).hexdigest()
    for item in json.loads(path.read_text())["identities"]:
        if hmac.compare_digest(digest, item["token_sha256"]):
            expiry = datetime.fromisoformat(item["expires_at"].replace("Z", "+00:00"))
            if expiry <= datetime.now(timezone.utc) or item.get("disabled", False):
                raise Denied("Expired or disabled identity")
            return Principal(
                item["id"], frozenset(item["domains"]), frozenset(item["scopes"]), item["paperless_token_env"]
            )
    raise Denied("Invalid credentials")
