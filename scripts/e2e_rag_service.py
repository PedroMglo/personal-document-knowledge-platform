"""Temporary real REST/MCP service for synthetic local RAG regression."""

import json
import os
import sys

import uvicorn

from knowledge.config import LocalLLMConfig, Registry
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.environ.update(json.loads((ROOT / "local/paperless.lab.json").read_text()))
    os.environ["KNOWLEDGE_OLLAMA_BASE"] = "http://127.0.0.1:11435"
    os.environ["KNOWLEDGE_API_BASE"] = "http://127.0.0.1:18181"
    registry = Registry.load()
    if sys.argv[1] == "api":
        from knowledge.api import create_app

        # Query-only approved model; source routing and index configuration stay identical.
        registry.domain("home").answer_model = LocalLLMConfig(
            model="qwen3:8b", revision="500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41"
        )
        registry.domain("sample").answer_model = registry.domain("home").answer_model
        app = create_app(registry)
        port = 18181
        for key in list(os.environ):
            if key.endswith("MIGRATION_URL") or key == "PAPERLESS_ADMIN_TOKEN":
                os.environ.pop(key)
    elif sys.argv[1] == "mcp":
        from knowledge.mcp_server import http_app

        for key in list(os.environ):
            if key.endswith("DATABASE_URL") or key.endswith("MIGRATION_URL") or key.startswith("PAPERLESS_"):
                os.environ.pop(key)
        app = http_app()
        port = 18182
    else:
        raise SystemExit("api or mcp required")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="critical", access_log=False)


if __name__ == "__main__":
    main()
