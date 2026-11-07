"""Generate an offline, reviewable production plan. Never connects or applies DDL."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml

from knowledge.config import Registry

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner-id", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.owner_id < 1:
        raise ValueError("A reviewed real Paperless owner ID is required")
    output = args.output.resolve()
    if not output.is_relative_to(ROOT / "local"):
        raise ValueError("Keep the deployment plan in this project's private local directory")
    os.umask(0o077)
    # Refuse to overwrite an earlier reviewed plan or private deployment config.
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    registry = Registry.load(ROOT / "config/domains.ai.example.yaml")
    for domain in registry.domains:
        domain.route.approved_owner_ids = [args.owner_id]
        assert "KB/Sintetico" in domain.route.deny_any_tags
    config = output / "domains.yaml"
    config.write_text(yaml.safe_dump(registry.model_dump(), sort_keys=False, allow_unicode=True))
    config.chmod(0o600)
    for stage in ["create", "grants", "pif-grants"]:
        result = subprocess.run([
            sys.executable, "-m", "scripts.provision_plan", "--config", str(config), "--stage", stage,
        ], cwd=ROOT, capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError("Plan generation failed; no SQL was executed")
        path = output / (stage + ".sql")
        path.write_bytes(result.stdout)
        path.chmod(0o600)
    roles = ["paperless_app", "pdkp_control_migrator", "pdkp_control_runtime"]
    for domain in registry.domains:
        roles += ["pdkp_" + domain.id + suffix for suffix in ["_migrator", "_runtime", "_pif_writer"]]
    plan = {
        "status": "PREPARED_NOT_APPLIED", "executes_sql": False,
        "existing_postgresql_only": True, "expected_host_port": 5432,
        "databases": ["paperless", registry.control_database, *[d.database for d in registry.domains]],
        "roles": roles,
        "pif_control": {"database": "knowledge_pif_control", "owner": "knowledge_pif_owner",
                        "status": "PENDING_PIF_DEPLOYMENT_CONFIRMATION"},
        "new_knowledge_databases_empty": True,
        "paperless_migration_preserves_ids_passwords_acl_originals": True,
        "starts_services": False, "network_changes": False,
        "approval_required": ["new databases and roles on existing production cluster",
                              "Paperless database and volume cutover",
                              "permanent inference deployment", "Tailscale Serve listeners"],
        "files": {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(output.iterdir())},
    }
    manifest = output / "plan.private.json"
    manifest.write_text(json.dumps(plan, indent=2) + "\n")
    manifest.chmod(0o600)
    print(json.dumps({"status": plan["status"], "databases": len(plan["databases"]),
                      "roles": len(roles), "pif_deployment_pending": True, "sql_executed": False}))


if __name__ == "__main__":
    main()
