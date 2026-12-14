{{ config(materialized='ephemeral') }}

select
    scan.scan_id,
    scan.scan_load_id,
    scan.policy_sha256,
    source.source_load_id,
    source.domain_id,
    source.paperless_id,
    source.paperless_version_id,
    source.status,
    source.route_revision,
    source.processing_profile,
    source.content_fingerprint,
    source.metadata_revision,
    source.has_archive_version
from {{ ref('stg_paperless_latest_scan') }} as scan
inner join {{ ref('stg_paperless_sources') }} as source
    on source.domain_id = scan.domain_id
    and source.route_revision = scan.route_revision
    and source.processing_profile = scan.processing_profile
