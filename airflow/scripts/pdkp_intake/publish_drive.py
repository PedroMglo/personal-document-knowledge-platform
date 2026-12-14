"""Publish Drive revisions and reconcile uncertain Paperless responses."""

import hashlib
import json
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

import psycopg2
from pdkp_intake.ledger import Ledger
from pdkp_intake.paperless import ArchiveError, ArchivePolicy, PaperlessArchive
from sources.pdkp_drive import DriveAPI, DriveInventoryError, UnsupportedDocument


def reconcile(ledger, archive, intent):
    if intent.policy_hash != archive.policy_hash:
        raise ArchiveError("Pending publication belongs to a different archive policy")
    new_document = intent.expected_root_id is None
    task = archive.find_task(intent.correlation, intent.task_uuid)
    if task is not None:
        if intent.task_uuid is None:
            ledger.record_task(intent.correlation, task["task_id"])
        if task.get("status") in {"pending", "started"}:
            return "pending"
        root_id, version_id = archive.task_document(task)
        if (new_document and root_id != version_id) or (not new_document and root_id != intent.expected_root_id):
            raise ArchiveError("Paperless consumption returned a different root")
        doc = archive.root(root_id)
    else:
        # A durable root enables read-only recovery even after the task disappears.
        root_id = intent.finalizing_root_id if new_document else intent.expected_root_id
        if root_id is None:
            return "unconfirmed"
        doc = archive.root(root_id)
        version_id = root_id if new_document else archive.correlated_update(doc, intent.correlation)
        if version_id is None:
            return "unconfirmed"

    expected_version = (version_id, intent.sha256)
    if archive.latest_version(doc) != expected_version:
        raise ArchiveError("Paperless content differs from the publication intent")
    archive.verify_archive(root_id, version_id, intent.sha256, correlation=intent.correlation)
    if new_document:
        if intent.finalizing_root_id not in (None, root_id):
            raise ArchiveError("Paperless owner transfer was recorded for a different root")
        if intent.finalizing_root_id is None or doc.get("owner") == archive.policy.publisher_user_id:
            archive.verify_private_root(doc, final=False, new_document=True)
            if intent.finalizing_root_id is None:
                ledger.begin_finalization(intent.correlation, root_id)
            archive.transfer_to_owner(root_id)
            doc = archive.root(root_id)
    archive.verify_private_root(doc, final=True, new_document=new_document)
    if archive.latest_version(doc) != expected_version:
        raise ArchiveError("Paperless content changed during owner transfer")
    ledger.confirm(intent.correlation, root_id, version_id)
    return "archived"


def start_publication(ledger, archive, drive, folder_id, folders, revision, staging_dir, max_bytes):
    if revision["download_allowed"] is not True:
        return "restricted"
    file_id, version = revision["file_id"], revision["drive_version"]
    previous = ledger.latest_completed(file_id)
    try:
        with drive.download(folder_id, file_id, version, folders=folders, staging_dir=staging_dir,
                            max_bytes=max_bytes) as payload:
            if previous is not None:
                if previous.policy_hash != archive.policy_hash:
                    raise ArchiveError("The saved document mapping belongs to another archive policy")
                root = archive.root(previous.root_id)
                archive.verify_private_root(root, final=True, new_document=False)
                if archive.latest_version(root) != (previous.version_id, previous.sha256):
                    raise ArchiveError("Paperless has diverged from the saved document mapping")
                archive.verify_archive(previous.root_id, previous.version_id, previous.sha256)
            binding = [folder_id, file_id, version, payload.sha256, archive.policy_hash]
            correlation = hashlib.sha256(json.dumps(binding, separators=(",", ":")).encode()).hexdigest()
            reuse = previous is not None and previous.sha256 == payload.sha256
            ledger.prepare(revision, payload, archive.policy_hash, correlation, previous, reuse_version=reuse)
            if reuse:
                return "same_content"
            new_task_id = archive.submit(payload, correlation, previous.root_id if previous else None)
            ledger.record_task(correlation, new_task_id)
            return "submitted"
    except UnsupportedDocument:
        return "unsupported"


def publish_batch(ledger, archive, drive, folder_id, staging_dir, max_bytes):
    tally = Counter()
    with ledger.serial_writer():
        for intent in ledger.inflight():
            try:
                tally[reconcile(ledger, archive, intent)] += 1
            except ArchiveError:
                tally["needs_review"] += 1
        revisions = ledger.next_revisions()
        folders = drive.folders(folder_id) if revisions else frozenset()
        for revision in revisions:
            try:
                outcome = start_publication(ledger, archive, drive, folder_id, folders, revision, staging_dir,
                                            max_bytes)
                tally[outcome] += 1
            except (DriveInventoryError, ArchiveError):
                tally["needs_review"] += 1
    return dict(tally)


def run(*, folder_id, oauth, database, paperless, policy, staging_dir, max_bytes, proxies=None):
    staging = Path(staging_dir)
    if not staging.is_absolute() or not staging.is_dir():
        raise ArchiveError("An absolute provisioned archive staging directory is required")
    drive = DriveAPI(**oauth, proxies=proxies)
    with closing(psycopg2.connect(**database)) as connection:
        with closing(PaperlessArchive(**paperless, policy=ArchivePolicy(**policy))) as archive:
            return publish_batch(Ledger(connection), archive, drive, folder_id, staging, max_bytes)


if __name__ == "__main__":
    try:
        result = run(**json.load(sys.stdin))
    except Exception as error:
        print(f"Drive publication failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))
    if result.get("needs_review") or result.get("unconfirmed"):
        sys.exit(1)
