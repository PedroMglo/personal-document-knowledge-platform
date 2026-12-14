with census as (
    select
        scan.scan_id,
        scan.visible_approved,
        scan.inventory_sha256,
        count(route.paperless_id) filter (where route.status <> 'revoked') as actual_count,
        encode(sha256(convert_to(coalesce(string_agg(
            concat_ws('|', route.paperless_id::text, route.status, coalesce(route.paperless_version_id::text, ''),
                route.content_fingerprint, route.metadata_revision, route.has_archive_version::text),
            E'\n' order by route.paperless_id
        ) filter (where route.status <> 'revoked'), ''), 'UTF8')), 'hex') as actual_sha256
    from {{ ref('stg_paperless_latest_scan') }} as scan
    left join {{ ref('paperless_current_routes') }} as route on route.scan_id = scan.scan_id
    group by scan.scan_id, scan.visible_approved, scan.inventory_sha256
)
select 'observation_mismatch' as issue
from census
where actual_count is distinct from visible_approved or actual_sha256 is distinct from inventory_sha256
union all
select 'domain_scan_count' as issue
from census
having count(*) <> 1
