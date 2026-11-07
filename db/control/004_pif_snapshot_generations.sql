-- Returning to an earlier set of sources must create a fresh monotonic dispatch.
-- Existing dispatch keys were the snapshot fingerprint before generation chaining.
ALTER TABLE pif_dispatches ADD COLUMN snapshot_fingerprint text;
UPDATE pif_dispatches SET snapshot_fingerprint=idempotency_key;
ALTER TABLE pif_dispatches ALTER COLUMN snapshot_fingerprint SET NOT NULL;
ALTER TABLE pif_dispatches ADD CONSTRAINT pif_snapshot_fingerprint_sha256
 CHECK(snapshot_fingerprint ~ '^[a-f0-9]{64}$');
CREATE INDEX pif_dispatches_latest_idx ON pif_dispatches(domain_id,created_at DESC);
