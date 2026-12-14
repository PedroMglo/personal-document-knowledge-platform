{{ config(materialized='ephemeral') }}

select distinct on (scan.domain_id)
    scan.domain_id,
    scan.scan_id,
    package.load_id as scan_load_id,
    scan.route_revision,
    scan.processing_profile,
    scan.policy_sha256,
    scan.visible_approved,
    scan.inventory_sha256,
    scan.observed_at,
    -- Loads from before webhook acknowledgement have no catalogue watermark.
    (to_jsonb(scan)->>'webhook_cutoff')::timestamptz as webhook_cutoff
from {{ source('paperless_raw', 'paperless_scans') }} as scan
inner join {{ source('paperless_raw', 'dlt_loads') }} as package
    on package.load_id = scan._dlt_load_id and package.status = 0
order by scan.domain_id, package.inserted_at desc, scan.observed_at desc, scan.scan_id desc
