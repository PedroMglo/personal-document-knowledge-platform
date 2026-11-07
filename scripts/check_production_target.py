"""Read-only preflight of the existing personal PostgreSQL, without copying secrets."""

import argparse
import json
import subprocess
from pathlib import Path

from psycopg import sql

from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_text())
    assert plan["status"] == "PREPARED_NOT_APPLIED" and plan["executes_sql"] is False
    databases = plan["databases"] + [plan["pif_control"]["database"]]
    roles = plan["roles"] + [plan["pif_control"]["owner"]]
    query = sql.SQL("""
SELECT json_build_object(
 'server_version', current_setting('server_version'),
 'pgvector_available', EXISTS(SELECT 1 FROM pg_available_extensions WHERE name='vector'),
 'requested_database_conflicts', (SELECT coalesce(json_agg(datname), '[]') FROM pg_database WHERE datname IN ({})),
 'requested_role_conflicts', (SELECT coalesce(json_agg(rolname), '[]') FROM pg_roles WHERE rolname IN ({}))
);
""").format(sql.SQL(",").join(map(sql.Literal, databases)), sql.SQL(",").join(map(sql.Literal, roles)))
    # Use the existing service's user in its own process. Never export its
    # password or collect the container's complete environment into our report.
    result = subprocess.run([
        "docker", "exec", "-i", "-u", "postgres", "pmglo-postgresql", "sh", "-c",
        'exec psql -U "$POSTGRES_USER" -d postgres -XAt -v ON_ERROR_STOP=1',
    ], input=query.as_string().encode(), capture_output=True, timeout=30)
    if result.returncode:
        save(ROOT / "local/production/cluster-inventory-error.private.json", {
            "stderr": result.stderr.decode(errors="replace"), "returncode": result.returncode,
        })
        raise RuntimeError("Read-only inventory failed; no production changes attempted")
    report = json.loads(result.stdout)
    report.update(read_only_inventory=True, existing_cluster_container="pmglo-postgresql",
                  existing_host_port=5432, production_databases_changed=False,
                  planned_databases_checked=len(databases), planned_roles_checked=len(roles))
    report["status"] = "PASS" if (
        report["pgvector_available"] and not report["requested_database_conflicts"]
        and not report["requested_role_conflicts"]
    ) else "REVIEW_REQUIRED"
    save(ROOT / "local/production/cluster-inventory.private.json", report)
    print(json.dumps({"status": report["status"], "read_only": True,
                      "databases_checked": len(databases), "roles_checked": len(roles),
                      "database_conflicts": len(report["requested_database_conflicts"]),
                      "role_conflicts": len(report["requested_role_conflicts"]),
                      "pgvector_available": report["pgvector_available"],
                      "production_databases_changed": False}))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__}))
        raise SystemExit(1) from None
