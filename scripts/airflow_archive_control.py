"""Archive the drained Knowledge catalogue's dispatch history in the reviewed window."""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from psycopg import sql
from psycopg.types.json import Jsonb

from knowledge.airflow_recovery import RELEASE, reviewed_connection
from knowledge.db import connection, record_airflow_retirement
from scripts.airflow_cutover_report import (
    CONTROL_KEYS,
    DOMAINS,
    SHA256,
    control_fingerprints,
    running_reconciliations,
)
from scripts.airflow_recovery import check_airflow_maintenance

SCHEMA = "knowledge_history"
REVIEWABLE = {"generation_matches", "revocation_recorded", "revision_requires_review"}


def compare_receipt(payload, manifest, dsn):
    digest = hashlib.sha256(payload).hexdigest()
    release = manifest["release"]
    if digest != manifest["comparison_sha256"] or not RELEASE.fullmatch(release):
        raise ValueError("The reviewed comparison and release are required")
    report = json.loads(payload)
    endpoint = reviewed_connection(dsn)
    binding = {key: endpoint[key] for key in ("host", "hostaddr", "port", "dbname") if key in endpoint}
    if (report["version"] != 1 or report["phase"] != "comparison" or report["release"] != release
            or report["databases"]["control"] != binding or report["control_history_unchanged"] is not True
            or set(report["control_history"]) != set(CONTROL_KEYS) or set(report["domains"]) != set(DOMAINS)
            or any(not domain["verified_scan"] or not all(domain["legacy_unchanged"].values())
                   or any(source["status"] not in REVIEWABLE for source in domain["sources"])
                   for domain in report["domains"].values())):
        raise ValueError("The comparison does not cover the frozen catalogue and both verified domains")
    if manifest["maintenance"]["environment"] == "prd":
        evidence = report.get("production_evidence", {})
        if (any(not SHA256.fullmatch(evidence.get(key, ""))
                for key in ("sha256", "deployment_receipt_sha256"))
                or any(not domain.get("production_publication") for domain in report["domains"].values())):
            raise ValueError("Production retirement requires verified publications for both approved Paperless revisions")
        drive = evidence.get("drive_audit", {})
        completed = drive.get("current_receipts_completed_in_run")
        if (not all(SHA256.fullmatch(drive.get(key, "")) for key in ("sha256", "snapshot_sha256"))
                or not drive.get("dag_run_id") or type(completed) is not int or completed < 1):
            raise ValueError("Production retirement requires verified archive coverage for the approved Drive folder")
    return report, digest


def verify_catalogue(conn, report):
    active_domains = conn.execute("""
        SELECT id,database_name,route_revision,last_paperless_scan_at,last_paperless_scan_route_revision
        FROM public.domains WHERE enabled
    """).fetchall()
    if {row["id"] for row in active_domains} != set(DOMAINS):
        raise ValueError("The enabled catalogue domains differ from the cutover")
    for row in active_domains:
        name = row["id"]
        scan = report["domains"][name]["verified_scan"]
        if (row["database_name"] != report["databases"][name]["dbname"]
                or row["route_revision"] != scan["route_revision"]
                or row["last_paperless_scan_route_revision"] != scan["route_revision"]
                or row["last_paperless_scan_at"] is None
                or not conn.execute("SELECT %s >= %s::timestamptz AS fresh",
                                    (row["last_paperless_scan_at"], scan["observed_at"])).fetchone()["fresh"]):
            raise ValueError("The current catalogue routes no longer match the reviewed comparison")
        proof = report["domains"][name].get("production_publication")
        if proof is not None:
            active = conn.execute("""
                SELECT index_batch_id::text AS batch_id,fingerprint,metadata_revision
                FROM public.document_routes WHERE domain_id=%s AND paperless_id=%s AND state='active'
            """, (name, proof["paperless_id"])).fetchone()
            if active != {key: proof[key] for key in ("batch_id", "fingerprint", "metadata_revision")}:
                raise ValueError("The approved production publication is no longer active in the catalogue")


def verify_archive_privileges(conn, backup_role, runtime_role):
    approved = conn.execute("""
        SELECT current_user NOT IN (%s,%s) AND %s<>%s
            AND EXISTS (SELECT FROM pg_roles WHERE rolname=%s AND rolcanlogin AND rolbypassrls AND NOT rolsuper)
            AND EXISTS (SELECT FROM pg_roles WHERE rolname=%s AND rolcanlogin AND NOT rolsuper) AS ready
    """, (backup_role, runtime_role, backup_role, runtime_role, backup_role, runtime_role)).fetchone()["ready"]
    if not approved:
        raise ValueError("The reviewed catalogue backup and runtime roles are required")
    conn.execute("CREATE SCHEMA IF NOT EXISTS knowledge_history")
    conn.execute(sql.SQL("GRANT USAGE ON SCHEMA knowledge_history TO {}").format(sql.Identifier(backup_role)))
    private = conn.execute("""
        SELECT n.nspowner=current_user::regrole
            AND NOT has_schema_privilege(%s,n.oid,'USAGE,CREATE')
            AND NOT EXISTS (
                SELECT FROM aclexplode(n.nspacl) a WHERE a.grantee<>n.nspowner
                    AND (a.grantee<>%s::regrole OR a.privilege_type<>'USAGE' OR a.is_grantable)
            ) AS safe
        FROM pg_namespace n WHERE n.nspname='knowledge_history'
    """, (runtime_role, backup_role)).fetchone()["safe"]
    if not private:
        raise ValueError("The catalogue archive has unexpected schema privileges")


def reviewed_interruptions(report, manifest):
    open_ids = {row["id"] for row in report.get("running_reconciliations", [])}
    approvals = manifest.get("reviewed_interrupted_reconciliations", {})
    if (not isinstance(approvals, dict) or set(approvals) != open_ids
            or any(not isinstance(note, str) or not note.strip() or len(note) > 2048 for note in approvals.values())):
        raise ValueError("The reviewed comparison requires an interruption decision for every running reconciliation")
    return approvals


def move_catalogue_history(conn, release, digest, snapshot, backup_role, interruptions):
    if {row["id"] for row in running_reconciliations(conn)} != set(interruptions):
        raise ValueError("The catalogue records a running reconciliation without a reviewed interruption decision")
    for table in CONTROL_KEYS:
        conn.execute(sql.SQL("ALTER TABLE {} SET SCHEMA knowledge_history").format(sql.Identifier("public", table)))
    detached = {}
    for relation, name in (("pif_dispatches", "pif_dispatches_domain_id_fkey"), ("outbox", "outbox_domain_id_fkey")):
        constraint = conn.execute("""
            SELECT pg_get_constraintdef(oid) AS definition FROM pg_constraint
            WHERE conname=%s AND contype='f' AND conrelid=%s::regclass AND confrelid='public.domains'::regclass
        """, (name, f"{SCHEMA}.{relation}")).fetchone()
        if constraint is None:
            raise ValueError("An expected catalogue history foreign key changed")
        detached[relation] = {"name": name, **constraint}
        conn.execute(sql.SQL("ALTER TABLE {} DROP CONSTRAINT {} RESTRICT").format(
            sql.Identifier(SCHEMA, relation), sql.Identifier(name)))
    conn.execute("""
        CREATE TABLE knowledge_history.catalogue_retirement (
            release text PRIMARY KEY, comparison_sha256 text NOT NULL, inventory jsonb NOT NULL,
            former_foreign_keys jsonb NOT NULL, reviewed_interrupted_reconciliations jsonb NOT NULL DEFAULT '{}',
            archived_at timestamptz NOT NULL DEFAULT clock_timestamp()
        )
    """)
    conn.execute("""
        INSERT INTO knowledge_history.catalogue_retirement(release,comparison_sha256,inventory,former_foreign_keys,
            reviewed_interrupted_reconciliations)
        VALUES (%s,%s,%s,%s,%s)
    """, (release, digest, Jsonb(snapshot), Jsonb(detached), Jsonb(interruptions)))
    conn.execute(sql.SQL("GRANT SELECT, MAINTAIN ON knowledge_history.catalogue_retirement TO {}").format(
        sql.Identifier(backup_role)))


def archive_catalogue(manifest, comparison, dsn):
    report, digest = compare_receipt(comparison, manifest, dsn)
    interruptions = reviewed_interruptions(report, manifest)
    release, settings = manifest["release"], manifest["maintenance"]
    if settings["environment"] not in {"dev", "prd"}:
        raise ValueError("Catalogue retirement requires an approved Airflow maintenance window")
    window = check_airflow_maintenance(settings, release)
    backup_role, runtime_role = manifest["backup_role"], manifest["runtime_role"]
    expected = report["control_history"]
    with connection(dsn) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(718205)")
        conn.execute("SET LOCAL search_path=pg_catalog")
        conn.execute("SET LOCAL row_security=off")
        conn.execute("SET LOCAL TIME ZONE 'UTC'")
        if conn.execute("SELECT current_database() AS name").fetchone()["name"] != report["databases"]["control"]["dbname"]:
            raise ValueError("Connected to a different catalogue database")
        conn.execute("LOCK TABLE public.domains, public.document_routes IN SHARE MODE")
        verify_catalogue(conn, report)
        locations = conn.execute("""
            SELECT count(to_regclass(format('public.%%I',name))) AS active,
                   count(to_regclass(format('knowledge_history.%%I',name))) AS archived
            FROM unnest(%s::text[]) AS names(name)
        """, (list(CONTROL_KEYS),)).fetchone()
        if (locations["active"], locations["archived"]) not in ((len(CONTROL_KEYS), 0), (0, len(CONTROL_KEYS))):
            raise ValueError("The catalogue state is partially archived")
        active = locations["active"] != 0
        schema = "public" if active else SCHEMA
        relations = sql.SQL(", ").join(sql.Identifier(schema, table) for table in CONTROL_KEYS)
        conn.execute(sql.SQL("LOCK TABLE {} IN ACCESS EXCLUSIVE MODE").format(relations))
        if control_fingerprints(conn, schema) != expected:
            raise ValueError("Catalogue history changed after the reviewed comparison")
        verify_archive_privileges(conn, backup_role, runtime_role)
        if active:
            move_catalogue_history(conn, release, digest, expected, backup_role, interruptions)
        receipt = conn.execute("""
            SELECT comparison_sha256,inventory,coalesce(to_jsonb(r)->'reviewed_interrupted_reconciliations','{}'::jsonb)
                AS interruptions FROM knowledge_history.catalogue_retirement r WHERE release=%s
        """, (release,)).fetchone()
        if (receipt != {"comparison_sha256": digest, "inventory": expected, "interruptions": interruptions}
                or control_fingerprints(conn, SCHEMA) != expected):
            raise ValueError("The archived catalogue does not match the reviewed comparison")
        safe = conn.execute("""
            WITH archived AS (
                SELECT to_regclass(format('knowledge_history.%%I',name)) AS oid FROM unnest(%s::text[]) AS names(name)
            )
            SELECT bool_and(
                oid IS NOT NULL AND has_table_privilege(%s,oid,'SELECT') AND has_table_privilege(%s,oid,'MAINTAIN')
                AND NOT has_table_privilege(%s,oid,'INSERT,UPDATE,DELETE,TRUNCATE')
                AND NOT EXISTS (SELECT FROM pg_depend d WHERE d.refobjid=archived.oid
                    AND d.refclassid='pg_class'::regclass AND d.classid='pg_rewrite'::regclass)
                AND NOT EXISTS (SELECT FROM pg_trigger g WHERE g.tgrelid=archived.oid AND NOT g.tgisinternal)
                AND NOT EXISTS (SELECT FROM pg_constraint k JOIN pg_class target ON target.oid=k.confrelid
                    WHERE k.contype='f' AND k.conrelid=archived.oid
                      AND target.relnamespace<>'knowledge_history'::regnamespace)
            ) AS safe FROM archived
        """, ([*CONTROL_KEYS, "catalogue_retirement"], backup_role, backup_role, backup_role)).fetchone()["safe"]
        if safe is not True or check_airflow_maintenance(settings, release) != window:
            raise ValueError("The archive permissions, dependencies or maintenance changed")
        record_airflow_retirement(conn, "control")
    return {"status": "CATALOGUE_ARCHIVED", "release": release, "comparison_sha256": digest, "inventory": expected,
            "reviewed_interrupted_reconciliations": len(interruptions)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Private JSON with deployment, role and comparison bindings")
    parser.add_argument("comparison", type=Path, help="Private cutover comparison approved for this window")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text())
        result = archive_catalogue(manifest, args.comparison.read_bytes(), os.environ[manifest["control_dsn_env"]])
    except Exception as error:
        print(f"Catalogue archive failed ({type(error).__name__})", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
