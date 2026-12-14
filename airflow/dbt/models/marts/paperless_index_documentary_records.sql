{{ config(tags=['pdkp_index']) }}

select receipt.delivery_key, receipt.batch_id, receipt.candidate_load_id,
       receipt.domain_id, receipt.paperless_id, receipt.payload->>'source_uuid' as source_uuid,
       record.payload->>'window_id' as chunk_id, record.payload->>'page_revision' as page_revision,
       record.payload->'documentary'->>'record_type' as record_type,
       record.payload->'documentary' as documentary
from {{ ref('paperless_index_deliveries') }} as receipt
join {{ ref('stg_paperless_index_candidates') }} as record
    on (record.delivery_key, record.batch_id, record.candidate_load_id)
        = (receipt.delivery_key, receipt.batch_id, receipt.candidate_load_id)
where record.kind = 'record'
