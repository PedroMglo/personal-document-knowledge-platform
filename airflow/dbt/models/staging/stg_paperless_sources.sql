{{ config(materialized='ephemeral') }}

select
    observation.domain_id,
    package.load_id as source_load_id,
    observation.paperless_id,
    observation.paperless_version_id,
    observation.status,
    observation.route_revision,
    observation.processing_profile,
    observation.content_fingerprint,
    observation.metadata_revision,
    observation.has_archive_version
from {{ source('paperless_raw', 'paperless_sources') }} as observation
inner join {{ source('paperless_raw', 'dlt_loads') }} as package
    on package.load_id = observation._dlt_load_id and package.status = 0
