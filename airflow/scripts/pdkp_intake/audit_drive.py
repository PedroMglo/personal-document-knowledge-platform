"""Verify Drive archive coverage against a stable inventory and the Paperless API."""

import argparse
import hashlib
import json
import os
import re
from collections import Counter
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import psycopg2
from pdkp_intake.ledger import publication_correlation
from pdkp_intake.paperless import ArchiveError, ArchivePolicy, PaperlessArchive
from psycopg2.extensions import parse_dsn
from psycopg2.extras import RealDictCursor
from sources.pdkp_drive import EXPORT_TYPES, JPEG, PDF, DriveInventoryError, google_id

DRIVE_DAG = "pdkp.documents.drive_archive"
ARCHIVE_FORMATS = {PDF: (PDF, "original"), JPEG: (JPEG, "original"), **EXPORT_TYPES}


def archive_snapshot(connection):
    with connection, connection.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        cur.execute("SET LOCAL row_security = off")
        cur.execute("SET LOCAL TIME ZONE 'UTC'")
        cur.execute("""
            WITH receipt AS (
                SELECT DISTINCT ON (file_id) file_id, drive_version, source_mime_type, archive_mime_type, export_policy,
                    sha256, byte_count, policy_hash, correlation, root_id, version_id, completed_at
                FROM pdkp_archive.drive_publications WHERE completed_at IS NOT NULL
                ORDER BY file_id, drive_version DESC
            )
            SELECT file_id, i.visibility, i.drive_version::text AS observed_revision, i.mime_type, i.download_allowed,
                   i.source_sha256, r.drive_version::text AS archived_revision, r.source_mime_type, r.archive_mime_type,
                   r.export_policy, r.sha256, r.byte_count, r.policy_hash, r.correlation,
                   r.root_id, r.version_id, r.completed_at
            FROM pdkp_raw.drive_inventory AS i FULL JOIN receipt AS r USING (file_id)
            ORDER BY file_id
        """)
        records = cur.fetchall()
        cur.execute("""
            SELECT file_id, drive_version::text AS revision FROM pdkp_archive.drive_publications
            WHERE completed_at IS NULL ORDER BY file_id, drive_version
        """)
        return records, cur.fetchall()


def read_snapshot(dsn):
    endpoint = parse_dsn(dsn)
    if (not endpoint.get("host") or any("," in endpoint.get(field, "") for field in ("host", "hostaddr", "port"))
            or (not endpoint["host"].startswith("/") and endpoint.get("sslmode") != "verify-full")):
        raise ValueError("Use one explicit archive database endpoint and authenticated TLS for remote access")
    with closing(psycopg2.connect(dsn)) as connection:
        return archive_snapshot(connection)


def drive_scope(row):
    if row["visibility"] is None:
        return "missing_inventory"
    if row["visibility"] == "unobserved":
        return "unobserved"
    if row["visibility"] != "observed":
        raise ValueError("Unexpected Drive inventory visibility")
    if row["download_allowed"] is not True:
        return "restricted"
    return "eligible" if row["mime_type"] in ARCHIVE_FORMATS else "unsupported"


def archive_check(archive, row):
    expected_format = ARCHIVE_FORMATS.get(row["source_mime_type"])
    if (row["policy_hash"] != archive.policy_hash
            or expected_format != (row["archive_mime_type"], row["export_policy"])):
        raise ArchiveError("The receipt belongs to a different archive policy")
    doc = archive.root(row["root_id"])
    archive.verify_private_root(doc, final=True, new_document=False)
    if archive.latest_version(doc) != (row["version_id"], row["sha256"]):
        raise ArchiveError("The current Paperless version differs from the verified receipt")
    archive.verify_archive(row["root_id"], row["version_id"], row["sha256"])
    archive.verify_original(row["root_id"], row["version_id"], row["sha256"], row["byte_count"])


def audit_archive(snapshot, archive, interval, *, folder_id):
    folder_id = google_id(folder_id)
    rows, pending = snapshot
    counts = Counter()
    issues = [{**entry, "issue": "pending_publication"} for entry in pending]
    observed_in_run = 0
    observed_files = set()
    for row in rows:
        identity = {"file_id": row["file_id"], "revision": row["observed_revision"]}
        if row["file_id"] in observed_files:
            issues.append({**identity, "issue": "duplicate_inventory"})
            continue
        observed_files.add(row["file_id"])
        scope = drive_scope(row)
        counts[scope] += 1
        if scope == "missing_inventory":
            issues.append({**identity, "issue": "receipt_without_inventory"})
        if row["completed_at"] is None:
            if scope == "eligible":
                issues.append({**identity, "issue": "missing_receipt"})
            continue
        if row["correlation"] != publication_correlation(folder_id, row["file_id"], row["archived_revision"],
                                                         row["sha256"], row["policy_hash"]):
            issues.append({**identity, "issue": "receipt_outside_approved_folder"})
            continue
        try:
            archive_check(archive, row)
        except ArchiveError:
            issues.append({**identity, "issue": "archive_requires_review"})
            continue
        if scope != "eligible":
            counts["preserved_originals"] += 1
            continue
        if (row["observed_revision"] != row["archived_revision"] or row["mime_type"] != row["source_mime_type"]
                or (row["export_policy"] == "original" and row["source_sha256"] is not None
                    and row["source_sha256"] != row["sha256"])):
            issues.append({**identity, "issue": "current_revision_not_verified"})
            continue
        counts["verified_current"] += 1
        observed_in_run += interval[0] <= row["completed_at"] <= interval[1]
    return {"counts": dict(counts), "current_receipts_completed_in_run": observed_in_run, "issues": issues,
            "status": "PASS" if observed_in_run and not issues else "INCOMPLETE"}


def selected_run(source):
    receipt = json.loads(source)
    run = receipt["dags"][DRIVE_DAG]
    if (receipt["environment"] != "production" or not re.fullmatch(r"[a-f0-9]{40}", receipt["release"])
            or run["run_type"] != "scheduled" or not run["dag_run_id"]):
        raise ValueError("Use the evidence for the selected scheduled production Drive run")
    start, end = (datetime.fromisoformat(run[key]) for key in ("start_date", "end_date"))
    if start.utcoffset() is None or end.utcoffset() is None or end < start:
        raise ValueError("Expected a complete scheduled run interval")
    return (receipt["release"], run["dag_run_id"], (start, end), receipt["drive_archive_targets"],
            receipt["deployment_receipt_sha256"])


def verify_targets(targets, dsn, paperless_base):
    postgres = targets["postgres"]
    endpoint = parse_dsn(dsn)
    paperless = targets["paperless"]
    url = urlsplit(paperless_base)
    port = url.port or {"http": 80, "https": 443}.get(url.scheme)
    if ((endpoint.get("host"), endpoint.get("port"), endpoint.get("dbname"))
            != (postgres["host"], str(postgres["port"]), postgres["database"])
            or endpoint.get("hostaddr") or (url.hostname, port) != (paperless["host"].lower(), paperless["port"])):
        raise ValueError("The audit endpoints differ from the selected production deployment")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="Private output of the PDKP production evidence collector")
    parser.add_argument("deployment_receipt", type=Path, help="Current Airflow-Management production deployment receipt")
    parser.add_argument("policy", type=Path, help="Private JSON with paperless endpoint and the active archive policy")
    parser.add_argument("output", type=Path, help="New private coverage report")
    parser.add_argument("--dsn-env", required=True, help="Name of the environment variable with the audit PostgreSQL DSN")
    parser.add_argument("--token-env", required=True, help="Name of the environment variable with the audit Paperless token")
    args = parser.parse_args()
    try:
        evidence = args.evidence.read_bytes()
        release, run, interval, targets, deployment_sha = selected_run(evidence)
        if hashlib.sha256(args.deployment_receipt.read_bytes()).hexdigest() != deployment_sha:
            raise ValueError("The effective deployment receipt changed since lineage collection")
        config = json.loads(args.policy.read_bytes())
        folder_id = google_id(config["drive_folder_id"])
        dsn = os.environ[args.dsn_env]
        verify_targets(targets, dsn, config["paperless"]["base"])
        snapshot = read_snapshot(dsn)
        with closing(PaperlessArchive(**config["paperless"], token=os.environ[args.token_env],
                                      policy=ArchivePolicy(**config["policy"]))) as archive:
            result = audit_archive(snapshot, archive, interval, folder_id=folder_id)
        if (snapshot != read_snapshot(dsn) or args.evidence.read_bytes() != evidence
                or hashlib.sha256(args.deployment_receipt.read_bytes()).hexdigest() != deployment_sha):
            raise ValueError("Archive inputs changed during collection")
        snapshot_bytes = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), default=str).encode()
        report = {**result, "version": 2, "environment": "production", "release": release, "dag_run_id": run,
                  "evidence_sha256": hashlib.sha256(evidence).hexdigest(),
                  "folder_id_sha256": hashlib.sha256(folder_id.encode()).hexdigest(),
                  "snapshot_sha256": hashlib.sha256(snapshot_bytes).hexdigest(),
                  "observed_at": datetime.now(UTC).isoformat()}
        with NamedTemporaryFile(mode="w", dir=args.output.parent, prefix=".archive-audit-", delete=False) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(report, stream, sort_keys=True)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
                os.link(temporary, args.output)
                directory = os.open(args.output.parent, os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            finally:
                temporary.unlink(missing_ok=True)
    except (OSError, ValueError, KeyError, TypeError, psycopg2.Error, ArchiveError, DriveInventoryError) as error:
        parser.exit(2, f"Drive audit unavailable ({type(error).__name__})\n")
    print(json.dumps({key: result[key] for key in ("status", "counts", "current_receipts_completed_in_run")}))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
