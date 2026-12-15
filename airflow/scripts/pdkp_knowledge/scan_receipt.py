"""Publish the last dbt-verified Paperless reconciliation in the domain catalogue."""

import json
import sys
from contextlib import closing

from sources.pdkp_paperless_inventory import source_scope

from .build_routes import LOAD_ID
from .index_activation import catalog, connect
from .paperless_pages import ObservationChanged, ScanSuperseded
from .verified_scan import current_scan


def record_scan(*, policy, database, control_database, control_database_name, load_ids):
    scope = source_scope(policy)
    if not isinstance(load_ids, list) or not load_ids or any(
        not isinstance(value, str) or not LOAD_ID.fullmatch(value) for value in load_ids
    ):
        raise ValueError("A verified Paperless load is required")
    with closing(connect(database, scope.database)) as domain, domain, domain.cursor() as cursor:
        scan = current_scan(cursor, scope, load_ids)

    with closing(connect(control_database, control_database_name)) as control, control, control.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED")
        catalog(cursor, scope)
        cursor.execute("""
            UPDATE public.domains
            SET last_paperless_scan_at=%s,
                last_paperless_scan_load_id=%s,
                last_paperless_scan_route_revision=%s,
                last_paperless_webhook_cutoff=%s
            WHERE id=%s AND database_name=%s AND route_revision=%s AND enabled
              AND (last_paperless_scan_at IS NULL OR last_paperless_scan_at < %s)
        """, (scan["observed_at"], scan["scan_load_id"], scope.route_revision, scan["webhook_cutoff"], scope.domain_id,
              scope.database, scope.route_revision, scan["observed_at"]))
        if not cursor.rowcount:
            cursor.execute("""
                SELECT 1 FROM public.domains
                WHERE id=%s AND database_name=%s AND route_revision=%s AND enabled
                  AND last_paperless_scan_route_revision=%s AND last_paperless_scan_load_id=%s
            """, (scope.domain_id, scope.database, scope.route_revision, scope.route_revision, scan["scan_load_id"]))
            if cursor.fetchone() is None:
                raise ObservationChanged("The Paperless scan receipt has been superseded")
    return {"recorded": True}


if __name__ == "__main__":
    try:
        result = record_scan(**json.load(sys.stdin))
    except ScanSuperseded:
        result = {"scan_superseded": True}
    except Exception as error:
        print(f"Paperless scan receipt failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))
