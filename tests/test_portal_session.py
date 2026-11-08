"""Authenticated portal capability discovery without credentials or SQL exposure."""

import asyncio
import hashlib
import json
from datetime import datetime, timedelta, timezone

import httpx

from knowledge.api import create_app
from knowledge.config import Registry


def test_session_requires_identity_and_returns_only_ui_capabilities(tmp_path, monkeypatch):
    token = "synthetic-portal-identity-without-production-access"
    identity = tmp_path / "identities.json"
    identity.write_text(
        json.dumps(
            {
                "identities": [
                    {
                        "id": "portal-synthetic-reader",
                        "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                        "domains": ["home"],
                        "scopes": ["read"],
                        "paperless_token_env": "SYNTHETIC_UNUSED_TOKEN",
                        "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                    }
                ]
            }
        )
    )
    identity.chmod(0o600)
    monkeypatch.setenv("KNOWLEDGE_IDENTITIES_FILE", str(identity))
    monkeypatch.setenv("PAPERLESS_PUBLIC_URL", "https://archive.example.test")
    app = create_app(Registry.load("config/domains.example.yaml"))

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            assert (await client.get("/v1/session")).status_code == 401
            response = await client.get("/v1/session", headers={"Authorization": "Bearer " + token})
            assert response.status_code == 200
            assert response.json() == {"scopes": ["read"], "paperless_url": "https://archive.example.test"}
            assert "no-store" in response.headers["cache-control"]
            assert token not in response.text and "TOKEN" not in response.text
            monkeypatch.setenv("PAPERLESS_PUBLIC_URL", "https://account:secret@archive.example.test/?token=hidden")
            response = await client.get("/v1/session", headers={"Authorization": "Bearer " + token})
            assert response.json() == {"scopes": ["read"], "paperless_url": None}
            assert "secret" not in response.text and "hidden" not in response.text

    asyncio.run(check())
