"""PostgreSQL records for archive intents and verified Paperless receipts."""

import hashlib
import json
from contextlib import contextmanager
from dataclasses import dataclass

from pdkp_intake.paperless import ArchiveError
from psycopg2.extras import RealDictCursor


def publication_correlation(folder_id, file_id, version, sha256, policy_hash):
    binding = [folder_id, file_id, version, sha256, policy_hash]
    return hashlib.sha256(json.dumps(binding, separators=(",", ":")).encode()).hexdigest()


@dataclass(frozen=True)
class Publication:
    file_id: str
    drive_version: str
    sha256: str
    policy_hash: str
    correlation: str
    expected_root_id: int | None
    task_uuid: str | None
    finalizing_root_id: int | None
    root_id: int | None
    version_id: int | None


class Ledger:
    def __init__(self, connection):
        self.conn = connection

    @contextmanager
    def serial_writer(self):
        # A session lock spans the commits before and after each HTTP mutation.
        with self.conn, self.conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(810541, 1)")
            if not cursor.fetchone()[0]:
                raise ArchiveError("Another Drive archive publisher is active")
        try:
            yield
        finally:
            with self.conn, self.conn.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(810541, 1)")

    def inflight(self):
        with self.conn, self.conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT file_id, drive_version::text, sha256, policy_hash, correlation, expected_root_id,
                       task_uuid::text, finalizing_root_id, root_id, version_id
                FROM pdkp_archive.drive_publications
                WHERE completed_at IS NULL ORDER BY created_at, file_id
            """)
            return [Publication(**row) for row in cursor]

    def next_revisions(self):
        with self.conn, self.conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("SELECT to_regclass('pdkp_raw.drive_inventory')")
            if cursor.fetchone()["to_regclass"] is None:
                return []  # dlt creates the table when it first observes a file.
            cursor.execute("""
                SELECT current.file_id, current.drive_version, current.mime_type, current.download_allowed
                FROM pdkp_raw.drive_inventory AS current
                WHERE current.visibility = 'observed' AND NOT EXISTS (
                    SELECT 1 FROM pdkp_archive.drive_publications AS delivery
                    WHERE delivery.file_id = current.file_id AND (
                        delivery.completed_at IS NULL OR delivery.drive_version >= current.drive_version::numeric
                    )
                )
                ORDER BY current.file_id
            """)
            return cursor.fetchall()

    def latest_completed(self, file_id):
        with self.conn, self.conn.cursor(cursor_factory=RealDictCursor) as cursor:
            cursor.execute("""
                SELECT file_id, drive_version::text, sha256, policy_hash, correlation, expected_root_id,
                       task_uuid::text, finalizing_root_id, root_id, version_id
                FROM pdkp_archive.drive_publications
                WHERE file_id = %s AND completed_at IS NOT NULL ORDER BY drive_version DESC LIMIT 1
            """, (file_id,))
            row = cursor.fetchone()
            return Publication(**row) if row else None

    def prepare(self, revision, payload, policy_hash, correlation, previous, *, reuse_version=False):
        root_id = previous.root_id if previous else None
        version_id = previous.version_id if reuse_version else None
        with self.conn, self.conn.cursor() as cursor:
            cursor.execute("""
                INSERT INTO pdkp_archive.drive_publications
                    (file_id, drive_version, source_mime_type, archive_mime_type, export_policy, sha256, byte_count,
                     policy_hash, correlation, expected_root_id, root_id, version_id, completed_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        CASE WHEN %s THEN now() END)
            """, (revision["file_id"], revision["drive_version"], revision["mime_type"], payload.mime_type,
                  payload.export_policy, payload.sha256, payload.size, policy_hash, correlation, root_id,
                  root_id if reuse_version else None, version_id, reuse_version))

    def record_task(self, correlation, task_uuid):
        with self.conn, self.conn.cursor() as cursor:
            cursor.execute("""
                UPDATE pdkp_archive.drive_publications SET task_uuid = %s
                WHERE correlation = %s AND completed_at IS NULL AND (task_uuid IS NULL OR task_uuid = %s)
            """, (task_uuid, correlation, task_uuid))
            if cursor.rowcount != 1:
                raise ArchiveError("Publication task does not match the saved intent")

    def begin_finalization(self, correlation, root_id):
        with self.conn, self.conn.cursor() as cursor:
            cursor.execute("""
                UPDATE pdkp_archive.drive_publications SET finalizing_root_id = %s
                WHERE correlation = %s AND finalizing_root_id IS NULL AND completed_at IS NULL
            """, (root_id, correlation))
            if cursor.rowcount != 1:
                raise ArchiveError("Publication could not record the owner transfer intent")

    def confirm(self, correlation, root_id, version_id):
        with self.conn, self.conn.cursor() as cursor:
            cursor.execute("""
                UPDATE pdkp_archive.drive_publications SET root_id = %s, version_id = %s, completed_at = now()
                WHERE correlation = %s AND completed_at IS NULL
                  AND (expected_root_id = %s OR finalizing_root_id = %s)
            """, (root_id, version_id, correlation, root_id, root_id))
            if cursor.rowcount != 1:
                raise ArchiveError("Publication receipt does not match its saved root")
