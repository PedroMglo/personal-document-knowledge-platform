{{ config(tags=['pdkp_index']) }}

with header as (
    select candidate.*,
           count(*) over (partition by delivery_key, batch_id, candidate_load_id) as header_count
    from {{ ref('stg_paperless_index_candidates') }} as candidate
    where kind = 'delivery'
), population as (
    select delivery_key, batch_id, candidate_load_id, count(*) as row_count
    from {{ ref('stg_paperless_index_candidates') }}
    group by delivery_key, batch_id, candidate_load_id
), chunk as (
    select candidate.*, candidate.payload->>'id' as chunk_id, candidate.payload->>'page' as physical_page,
           candidate.payload->>'chunk_no' as chunk_no,
           candidate.payload->>'text' as content, candidate.payload->>'content_sha256' as content_hash
    from {{ ref('stg_paperless_index_candidates') }} as candidate
    where kind = 'chunk'
), record as (
    select candidate.*, candidate.payload->>'window_id' as chunk_id,
           candidate.payload->'documentary' as documentary,
           case candidate.domain_id when 'home' then candidate.payload->'documentary'->>'entity_id'
               when 'personal' then candidate.payload->'documentary'->>'proposal_key' end as record_identity,
           coalesce(candidate.payload->'documentary'->>'evidence_start',
                    candidate.payload->'documentary'->'evidence'->>'start') as quote_start,
           coalesce(candidate.payload->'documentary'->>'evidence_end',
                    candidate.payload->'documentary'->'evidence'->>'end') as quote_end,
           coalesce(candidate.payload->'documentary'->>'evidence_quote',
                    candidate.payload->'documentary'->'evidence'->>'excerpt') as quote,
           coalesce(candidate.payload->'documentary'->>'source_hash',
                    candidate.payload->'documentary'->'evidence'->>'source_hash') as quote_hash,
           coalesce(candidate.payload->'documentary'->>'physical_page',
                    candidate.payload->'documentary'->'evidence'->>'page') as quote_page,
           coalesce(candidate.payload->'documentary'->>'paperless_document_id',
                    candidate.payload->'documentary'->'evidence'->>'paperless_document_id') as quote_document_id,
           coalesce(candidate.payload->'documentary'->>'extraction_run_id',
                    candidate.payload->'documentary'->'evidence'->>'execution_id') as quote_execution_id,
           coalesce(candidate.payload->'documentary'->>'model_revision',
                    candidate.payload->'documentary'->'evidence'->>'model_revision') as quote_model_revision
    from {{ ref('stg_paperless_index_candidates') }} as candidate
    where kind = 'record'
), chunks as (
    select delivery_key, batch_id, candidate_load_id,
           count(*) as count, count(distinct chunk_id) as unique_ids, count(distinct chunk_no) as unique_ordinals,
           bool_and((
               chunk.domain_id = header.domain_id and chunk.paperless_id = header.paperless_id
               and chunk.chunk_id ~ '^[0-9a-f-]{36}$' and chunk.chunk_no ~ '^[0-9]{1,10}$'
               and jsonb_typeof(chunk.payload->'text') = 'string'
               and encode(sha256(convert_to(chunk.content, 'UTF8')), 'hex') = chunk.content_hash
               and chunk.payload->>'page_revision' ~ '^[0-9a-f]{64}$'
               and chunk.payload->'gpu'->>'model' = header.payload->>'embedding_model'
               and chunk.payload->'gpu'->>'revision' = header.payload->>'embedding_revision'
               and chunk.payload->'gpu'->>'input_sha256' ~ '^[0-9a-f]{64}$'
               and chunk.payload->'gpu'->>'vram_bytes' ~ '^[1-9][0-9]*$'
               and case when chunk.physical_page ~ '^[1-9][0-9]{0,4}$'
                           and header.payload->>'page_count' ~ '^[1-9][0-9]{0,4}$'
                        then chunk.physical_page::integer <= (header.payload->>'page_count')::integer else false end
               and case when jsonb_typeof(chunk.payload->'embedding') = 'array' then
                   jsonb_array_length(chunk.payload->'embedding') = 1024
                   and not jsonb_path_exists(chunk.payload->'embedding', '$[*] ? (@.type() != "number")')
                   and jsonb_path_exists(chunk.payload->'embedding', '$[*] ? (@ != 0)')
                   else false end
           ) is true) as valid
    from chunk join header using (delivery_key, batch_id, candidate_load_id)
    group by delivery_key, batch_id, candidate_load_id
), records as (
    select record.delivery_key, record.batch_id, record.candidate_load_id,
           count(*) as count, count(distinct record_identity) as unique_ids,
           bool_and((
               chunk.chunk_id is not null and record.domain_id = header.domain_id
               and record.paperless_id = header.paperless_id
               and record.payload->>'page_revision' = chunk.payload->>'page_revision'
               and chunk.payload->>'extract' = 'true'
               and record.quote_hash = chunk.content_hash and record.quote_page = chunk.physical_page
               and record.quote_document_id = header.paperless_id::text and record.quote_execution_id = header.batch_id
               and record.quote_model_revision = header.payload->>'extraction_revision'
               and record.payload->'gpu'->>'model' = header.payload->>'extraction_model'
               and record.payload->'gpu'->>'revision' = record.quote_model_revision
               and record.payload->'gpu'->>'input_sha256' ~ '^[0-9a-f]{64}$'
               and record.payload->'gpu'->>'vram_bytes' ~ '^[1-9][0-9]*$'
               and length(record.quote) >= 8
               and case when record.quote_start ~ '^[0-9]{1,6}$' and record.quote_end ~ '^[0-9]{1,6}$' then
                   record.quote_end::integer > record.quote_start::integer
                   and substring(chunk.content from record.quote_start::integer + 1
                                 for greatest(record.quote_end::integer - record.quote_start::integer, 0))
                       = record.quote
                   else false end
               and case header.domain_id
                   when 'home' then record.documentary->>'validation_state' = 'proposed'
                       and record.documentary->>'source_id' = header.payload->>'source_uuid'
                       and record.documentary->>'source_revision' = header.payload->>'content_fingerprint'
                       and record.documentary->>'record_type' in ('home.room.v1', 'home.material.v1',
                           'home.equipment.v1', 'home.energy.v1', 'home.maintenance.v1', 'home.relation.v1',
                           'home.proposal.v1')
                   when 'personal' then record.documentary->>'state' = 'proposed'
                       and record.documentary->>'record_type' = 'document.fact.v1'
                       and record.documentary->>'source_fingerprint' = header.payload->>'content_fingerprint'
                   else false end
           ) is true) as valid
    from record
    join header using (delivery_key, batch_id, candidate_load_id)
    left join chunk on (chunk.delivery_key, chunk.batch_id, chunk.candidate_load_id, chunk.chunk_id)
        = (record.delivery_key, record.batch_id, record.candidate_load_id, record.chunk_id)
    group by record.delivery_key, record.batch_id, record.candidate_load_id
)
select header.*,
       (
           header_count = 1 and header.delivery_key ~ '^[0-9a-f]{64}$' and header.batch_id ~ '^[0-9a-f-]{36}$'
           and header.payload->>'source_uuid' ~ '^[0-9a-f-]{36}$'
           and header.payload->>'recipe_sha256' ~ '^[0-9a-f]{64}$'
           and header.payload->>'embedding_revision' ~ '^[0-9a-f]{64}$'
           and header.payload->>'extraction_revision' ~ '^[0-9a-f]{64}$'
           and population.row_count = 1 + chunks.count + coalesce(records.count, 0)
           and chunks.count::text = header.payload->>'chunk_count' and chunks.count > 0
           and chunks.unique_ids = chunks.count and chunks.unique_ordinals = chunks.count and chunks.valid
           and coalesce(records.count, 0)::text = header.payload->>'record_count'
           and coalesce(records.unique_ids = records.count and records.valid, records.count is null)
       ) is true as evidence_valid
from header
join population using (delivery_key, batch_id, candidate_load_id)
left join chunks using (delivery_key, batch_id, candidate_load_id)
left join records using (delivery_key, batch_id, candidate_load_id)
