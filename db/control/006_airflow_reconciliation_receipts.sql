ALTER TABLE public.domains
    ADD COLUMN last_paperless_scan_at timestamptz,
    ADD COLUMN last_paperless_scan_load_id text,
    ADD COLUMN last_paperless_scan_route_revision integer,
    ADD CONSTRAINT domains_paperless_scan_receipt CHECK (
        num_nonnulls(last_paperless_scan_at, last_paperless_scan_load_id, last_paperless_scan_route_revision) IN (0, 3)
        AND (last_paperless_scan_load_id IS NULL OR last_paperless_scan_load_id ~ '^[A-Za-z0-9._-]{1,128}$')
        AND (last_paperless_scan_route_revision IS NULL OR last_paperless_scan_route_revision > 0)
    );
