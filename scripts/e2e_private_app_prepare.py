"""Create per-service private runtime inputs; never embeds secrets in images."""

import hashlib
import json
import os
import secrets

import yaml

from knowledge.config import Registry
from scripts.e2e_pif_prepare import save
from scripts.e2e_pif_private_prepare import PRIVATE_STATE
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.umask(0o077)
    state = json.loads(PRIVATE_STATE.read_text())
    os.environ.update(state["environment"])
    archive_tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    os.environ.update(archive_tokens)
    registry = Registry.model_validate(state["registry"])
    registry.sync_token_env = "PAPERLESS_SYNC_TOKEN"
    directory = ROOT / "local/e2e_real/app-runtime"
    directory.mkdir(mode=0o700, exist_ok=True)
    config = directory / "domains.yaml"
    config.write_text(yaml.safe_dump(registry.model_dump(), allow_unicode=True))
    config.chmod(0o600)
    variables = {
        name: os.environ[name]
        for name in [
            registry.control_dsn_env,
            *[d.dsn_env for d in registry.domains],
            registry.paperless_api_env,
        ]
    }
    variables.update(
        KNOWLEDGE_OLLAMA_BASE="http://127.0.0.1:11435",
        KNOWLEDGE_MODEL_PATH="/models/potion",
        PAPERLESS_READER_TOKEN=archive_tokens["PAPERLESS_READER_TOKEN"],
        PAPERLESS_PRIVATE_QUERY_TOKEN=state["private_paperless_token"],
        PAPERLESS_PUBLIC_URL="http://localhost:18080",
    )
    assert not any(
        "MIGRATION" in name or "ADMIN" in name or name == "PIF_HOME_SINK_DSN" for name in variables
    )
    save(directory / "api.runtime.json", variables)
    save(directory / "mcp.runtime.json", {"KNOWLEDGE_API_BASE": "http://127.0.0.1:18193"})
    credential_file = directory / "credentials.private.json"
    credentials = (
        json.loads(credential_file.read_text())
        if credential_file.exists()
        else {
            name: secrets.token_urlsafe(40)
            for name in ["private-reviewer", "maintenance-reader", "source-denied"]
        }
    )
    identities = []
    for name, token in credentials.items():
        identities.append(
            {
                "id": name,
                "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                "domains": ["home"] if name == "maintenance-reader" else [state["domain"]["id"]],
                "scopes": ["read", "review", "admin"] if name == "private-reviewer" else ["read"],
                "expires_at": "2027-01-01T00:00:00Z",
                "paperless_token_env": "PAPERLESS_PRIVATE_QUERY_TOKEN"
                if name == "private-reviewer"
                else "PAPERLESS_READER_TOKEN",
            }
        )
    save(directory / "identities.json", {"identities": identities})
    save(credential_file, credentials)
    print(
        json.dumps(
            {
                "runtime_files": "prepared",
                "private_modes": True,
                "per_service_secrets": True,
                "api_has_no_migrator_or_pif_writer": True,
                "mcp_has_no_database_credentials": True,
            }
        )
    )


if __name__ == "__main__":
    main()
