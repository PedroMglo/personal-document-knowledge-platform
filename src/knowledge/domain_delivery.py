"""Domain-specific evidence checks invoked through adapter hooks."""


def home_evidence_errors(conn, prepared, run_id, project, pipeline):
    return conn.execute(
        "SELECT count(*) AS n FROM core.documented_entities e LEFT JOIN documents.chunks c ON c.source_id=e.source_id "
        "AND c.page_no=e.physical_page AND c.content_hash=e.source_hash "
        "WHERE e.source_id=%s AND e.pif_project=%s AND e.pif_pipeline=%s AND "
        "(e.extraction_run_id<>%s OR e.source_revision<>%s OR c.id IS NULL OR "
        "substring(c.content FROM e.evidence_start+1 FOR e.evidence_end-e.evidence_start) IS DISTINCT FROM e.evidence_quote)",
        (prepared.source_id, project, pipeline, run_id, prepared.fingerprint),
    ).fetchone()["n"]


def generic_evidence_errors(conn, prepared, run_id, project, pipeline):
    return conn.execute(
        "SELECT count(*) AS n FROM ingestion.proposals p LEFT JOIN documents.chunks c ON c.source_id=p.source_id "
        "AND c.content_hash=p.evidence->>'source_hash' AND c.page_no=(p.evidence->>'page')::integer "
        "WHERE p.source_id=%s AND p.pif_project=%s AND p.pif_pipeline=%s AND "
        "(p.source_fingerprint<>%s OR p.evidence->>'pif_run_id' IS DISTINCT FROM %s OR c.id IS NULL OR "
        "p.evidence->>'excerpt' IS NULL OR length(p.evidence->>'excerpt')<8 OR position(p.evidence->>'excerpt' in c.content)<1)",
        (prepared.source_id, project, pipeline, prepared.fingerprint, run_id),
    ).fetchone()["n"]
