{{ config(tags=['pdkp_index']) }}

select distinct on (candidate.delivery_key)
    candidate.delivery_key, candidate.batch_id, candidate.domain_id, candidate.paperless_id,
    candidate.candidate_load_id, candidate.loaded_at, candidate.payload,
    route.scan_id as current_scan_id, route.scan_load_id as current_scan_load_id
from {{ ref('paperless_index_quality') }} as candidate
inner join {{ ref('int_paperless_current_routes') }} as route
    on route.domain_id = candidate.domain_id and route.paperless_id = candidate.paperless_id
    and route.source_load_id = candidate.payload->>'source_load_id'
    and route.route_revision::text = candidate.payload->>'route_revision'
    and route.policy_sha256 = candidate.payload->>'policy_sha256'
    and route.processing_profile = candidate.payload->>'processing_profile'
    and route.paperless_version_id::text = candidate.payload->>'paperless_version_id'
    and route.content_fingerprint = candidate.payload->>'content_fingerprint'
    and route.metadata_revision = candidate.payload->>'metadata_revision'
where route.status = 'ready' and candidate.evidence_valid
order by candidate.delivery_key, candidate.loaded_at, candidate.batch_id
