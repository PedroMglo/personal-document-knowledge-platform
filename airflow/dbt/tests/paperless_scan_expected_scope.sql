{% set expected_domain = var('pdkp_expected_domain', none) %}
{% set expected_policy = var('pdkp_expected_policy', none) %}
{% set expected_revision = var('pdkp_expected_revision', none) %}
{% set expected_loads = var('pdkp_expected_loads', []) %}

{% if expected_domain is not none and expected_policy is not none and expected_revision is not none %}
select count(*) as found_scans
from {{ ref('paperless_current_scan') }}
having count(*) <> 1 or count(*) filter (
    where domain_id = '{{ expected_domain }}'
      and policy_sha256 = '{{ expected_policy }}'
      and route_revision = {{ expected_revision | int }}
      and (
          false
          {% for load_id in expected_loads %}
          or scan_load_id = '{{ load_id }}'
          {% endfor %}
      )
) <> 1
{% else %}
select 0 as found_scans where false
{% endif %}
