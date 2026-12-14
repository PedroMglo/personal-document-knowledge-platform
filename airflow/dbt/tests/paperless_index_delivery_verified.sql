{{ config(tags=['pdkp_index']) }}

{% set receipts = var('pdkp_expected_index_receipts', []) %}
{% set inventory_loads = var('pdkp_expected_loads', []) %}
{% if receipts and inventory_loads %}
with expected(delivery_key, candidate_load_id) as (
    values {% for item in receipts %}
       ('{{ item.delivery_key }}', '{{ item.load_id }}'){{ ',' if not loop.last }}
    {% endfor %}
)
select expected.delivery_key
from expected
left join {{ ref('paperless_index_deliveries') }} as candidate
    on candidate.delivery_key = expected.delivery_key and candidate.candidate_load_id = expected.candidate_load_id
where candidate.delivery_key is null
   or not (
      false
      {% for load_id in inventory_loads %}
      or candidate.current_scan_load_id = '{{ load_id }}'
      {% endfor %}
   )
{% else %}
select 'missing_expected_delivery' as delivery_key
{% endif %}
