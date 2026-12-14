CREATE SCHEMA pdkp_archive;

CREATE TABLE pdkp_archive.drive_publications (
    file_id text NOT NULL CHECK (file_id ~ '^[A-Za-z0-9_-]+$'),
    drive_version numeric(20, 0) NOT NULL CHECK (drive_version > 0),
    source_mime_type text NOT NULL,
    archive_mime_type text NOT NULL,
    export_policy text NOT NULL,
    sha256 text NOT NULL CHECK (sha256 ~ '^[a-f0-9]{64}$'),
    byte_count bigint NOT NULL CHECK (byte_count > 0),
    policy_hash text NOT NULL CHECK (policy_hash ~ '^[a-f0-9]{64}$'),
    correlation text NOT NULL UNIQUE CHECK (correlation ~ '^[a-f0-9]{64}$'),
    expected_root_id bigint CHECK (expected_root_id > 0),
    task_uuid uuid UNIQUE,
    finalizing_root_id bigint CHECK (finalizing_root_id > 0),
    root_id bigint CHECK (root_id > 0),
    version_id bigint CHECK (version_id > 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    PRIMARY KEY (file_id, drive_version),
    CHECK (finalizing_root_id IS NULL OR (expected_root_id IS NULL AND task_uuid IS NOT NULL)),
    CHECK (root_id IS NULL OR expected_root_id IS NULL OR root_id = expected_root_id),
    CHECK ((completed_at IS NULL AND root_id IS NULL AND version_id IS NULL) OR
           (completed_at IS NOT NULL AND root_id IS NOT NULL AND version_id IS NOT NULL)),
    CHECK (completed_at IS NULL OR expected_root_id IS NOT NULL OR
           (finalizing_root_id IS NOT NULL AND finalizing_root_id = root_id))
);

CREATE UNIQUE INDEX drive_publications_one_inflight
    ON pdkp_archive.drive_publications (file_id) WHERE completed_at IS NULL;
