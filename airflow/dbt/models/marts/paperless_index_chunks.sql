{{ config(tags=['pdkp_index']) }}

select receipt.delivery_key, receipt.batch_id, receipt.candidate_load_id,
       receipt.domain_id, receipt.paperless_id, receipt.payload->>'source_uuid' as source_uuid,
       chunk.payload->>'id' as chunk_id, (chunk.payload->>'chunk_no')::bigint as chunk_no,
       (chunk.payload->>'page')::integer as physical_page,
       chunk.payload->>'text' as content, chunk.payload->>'content_sha256' as content_sha256,
       chunk.payload->>'page_revision' as page_revision, receipt.payload->>'model_key' as model_key,
       chunk.payload->'embedding' as embedding
from {{ ref('paperless_index_deliveries') }} as receipt
join {{ ref('stg_paperless_index_candidates') }} as chunk
    on (chunk.delivery_key, chunk.batch_id, chunk.candidate_load_id)
        = (receipt.delivery_key, receipt.batch_id, receipt.candidate_load_id)
where chunk.kind = 'chunk'
