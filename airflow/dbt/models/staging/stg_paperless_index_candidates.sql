{{ config(tags=['pdkp_index']) }}

select
    candidate.delivery_key,
    candidate.batch_id,
    candidate.domain_id,
    candidate.paperless_id,
    candidate.kind,
    candidate.payload,
    package.load_id as candidate_load_id,
    package.inserted_at as loaded_at
from {{ source('paperless_index_raw', 'paperless_index_candidates') }} as candidate
inner join {{ source('paperless_index_raw', 'dlt_loads') }} as package
    on package.load_id = candidate._dlt_load_id and package.status = 0
