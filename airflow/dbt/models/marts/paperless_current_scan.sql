select domain_id, scan_id, scan_load_id, route_revision, processing_profile, policy_sha256, observed_at, webhook_cutoff
from {{ ref('stg_paperless_latest_scan') }}
