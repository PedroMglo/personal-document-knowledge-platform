"""Synthetic credentials only; never loads personal infrastructure credentials."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def configure(owners=False):
    os.environ.update(
        {
            "CONTROL_DATABASE_URL": "postgresql://control_runtime:lab-control_runtime@127.0.0.1:55439/knowledge_control",
            "CONTROL_MIGRATION_URL": "postgresql://control_owner:lab-control_owner@127.0.0.1:55439/knowledge_control",
            "HOME_DATABASE_URL": "postgresql://home_runtime:lab-home_runtime@127.0.0.1:55439/home_knowledge",
            "HOME_MIGRATION_URL": "postgresql://home_owner:lab-home_owner@127.0.0.1:55439/home_knowledge",
            "SAMPLE_DATABASE_URL": "postgresql://sample_runtime:lab-sample_runtime@127.0.0.1:55439/sample_knowledge",
            "SAMPLE_MIGRATION_URL": "postgresql://sample_owner:lab-sample_owner@127.0.0.1:55439/sample_knowledge",
            "PAPERLESS_API_BASE": "http://127.0.0.1:18080",
            "PAPERLESS_PUBLIC_URL": "http://localhost:18080",
            "KNOWLEDGE_API_BASE": "http://127.0.0.1:18081",
            "KNOWLEDGE_MODEL_PATH": str(ROOT / "local/models/potion"),
            "KNOWLEDGE_CONFIG": str(ROOT / "local/domains.lab.yaml"),
            "KNOWLEDGE_IDENTITIES_FILE": str(ROOT / "local/identities.lab.json"),
            "KNOWLEDGE_WEBHOOK_TOKEN": "synthetic-webhook-secret-abcdefghijklmnopqrstuvwxyz",
        }
    )
    from scripts.lab_credentials import load

    private = load()
    if private:
        os.environ.update(private["environment"])
    if owners:
        os.environ["CONTROL_DATABASE_URL"] = os.environ["CONTROL_MIGRATION_URL"]
        os.environ["HOME_DATABASE_URL"] = os.environ["HOME_MIGRATION_URL"]
        os.environ["SAMPLE_DATABASE_URL"] = os.environ["SAMPLE_MIGRATION_URL"]
