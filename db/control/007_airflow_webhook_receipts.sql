-- Apply as the catalogue table owner so the trigger can see all domain receipts.
ALTER TABLE public.domains
    ADD COLUMN last_paperless_webhook_cutoff timestamptz;

ALTER TABLE public.webhook_hints ALTER COLUMN received_at SET DEFAULT clock_timestamp();
CREATE INDEX webhook_hints_pending_received_idx ON public.webhook_hints(received_at)
    WHERE processed_at IS NULL;

-- Each domain login only sees its own receipt. The trigger checks every enabled
-- route without making the hint queue or other domains visible to those logins.
CREATE FUNCTION public.confirm_paperless_webhook_hints() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog SET row_security = off
AS $function$
DECLARE
    cutoff timestamptz;
BEGIN
    IF NEW.last_paperless_webhook_cutoff IS NULL OR NOT NEW.enabled
        OR NEW.last_paperless_scan_route_revision IS DISTINCT FROM NEW.route_revision THEN
        RETURN NULL;
    END IF;

    -- The second of two concurrent receipt transactions needs to see both
    -- commits. The queries after the lock use a fresh READ COMMITTED snapshot.
    PERFORM pg_advisory_xact_lock(718207);
    SELECT min(last_paperless_webhook_cutoff) INTO cutoff
    FROM public.domains WHERE enabled
    HAVING bool_and(last_paperless_webhook_cutoff IS NOT NULL
                    AND last_paperless_webhook_cutoff <= clock_timestamp()
                    AND last_paperless_scan_route_revision IS NOT DISTINCT FROM route_revision);

    UPDATE public.webhook_hints SET processed_at = clock_timestamp()
    WHERE processed_at IS NULL AND received_at < cutoff;
    RETURN NULL;
END;
$function$;
REVOKE EXECUTE ON FUNCTION public.confirm_paperless_webhook_hints() FROM PUBLIC;

CREATE TRIGGER confirm_paperless_webhook_hints
AFTER UPDATE OF last_paperless_webhook_cutoff ON public.domains
FOR EACH ROW EXECUTE FUNCTION public.confirm_paperless_webhook_hints();
