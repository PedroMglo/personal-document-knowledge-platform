"""Read the current inventory for an approved Paperless scope."""

from .paperless_pages import ObservationChanged, ScanSuperseded


def current_scan(cursor, scope, load_ids=None):
    cursor.execute("""
        SELECT scan_load_id, observed_at, webhook_cutoff
        FROM pdkp_models.paperless_current_scan
        WHERE domain_id=%s AND route_revision=%s AND processing_profile=%s AND policy_sha256=%s
    """, (scope.domain_id, scope.route_revision, scope.processing_profile, scope.policy_hash))
    scans = cursor.fetchall()
    if len(scans) != 1:
        raise ObservationChanged("The approved Paperless inventory scope is unavailable")
    scan = scans[0]
    if load_ids is not None and scan["scan_load_id"] not in load_ids:
        raise ScanSuperseded("The verified Paperless scan has been superseded")
    return scan
