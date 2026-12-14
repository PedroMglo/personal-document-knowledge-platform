"""Capture or compare PDKP cutover evidence using read-only PostgreSQL snapshots."""

import argparse
import hashlib
import json
import os
import re
import sys
from collections import Counter
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from psycopg import sql

from knowledge.airflow_recovery import DATABASE_NAME, RELEASE, reviewed_connection
from knowledge.backup import file_digest, publish_file
from knowledge.db import connection
from scripts.airflow_production_evidence import (
    DAGS,
    DRIVE_DAG,
    INDEX,
    LOAD_ID,
    check_deployment,
    reviewed_binding,
)

DOMAINS = ("home", "personal")
SHA256 = re.compile(r"[a-f0-9]{64}")
OPEN_DISPATCH = {"pending", "failed"}
OPEN_OUTBOX = {"pending", "failed", "dispatched"}
CONTROL_KEYS = {"pif_dispatches": "idempotency_key", "outbox": "id", "sync_runs": "id"}
CONTROL_HISTORY = tuple(f"public.{table}" for table in CONTROL_KEYS)
DOMAIN_HISTORY = (
    "public.pif_receipts", "ingestion.ai_runs", "ingestion.documentary_reviews", "ingestion.proposals", "ingestion.jobs",
    "documents.chunks", "search.chunk_embeddings", "documents.readable_chunks", "search.readable_embeddings",
)
HOME_HISTORY = (
    "core.documented_entities", "core.documented_rooms", "core.documented_materials",
    "core.documented_equipment", "core.documented_energy", "core.documented_maintenance",
    "core.documented_relations", "ingestion.ai_pending_entities",
)
SOURCE_HISTORY = (
    "documents.sources.activation_run_id", "documents.sources.requested_pif_run_id",
    "documents.sources.requested_pif_created",
)
DOMAIN_ROUTINES = ("public.pif_receipt_mode_guard()", "search.check_embedding_dimension()")

# Follow dependent relations (including view rewrite rules and partitions) and list
# the other objects attached to them, such as foreign keys, policies and triggers.
RETIREMENT_CATALOGUE = """
    WITH RECURSIVE roots(candidate,classid,objid,objsubid) AS (
        SELECT name,'pg_catalog.pg_class'::regclass,to_regclass(name)::oid,0
        FROM unnest(%s::text[]) AS names(name)
        UNION ALL
        SELECT name,'pg_catalog.pg_proc'::regclass,to_regprocedure(name)::oid,0
        FROM unnest(%s::text[]) AS names(name)
        UNION ALL
        SELECT name,'pg_catalog.pg_class'::regclass,a.attrelid,a.attnum::int
        FROM unnest(%s::text[]) AS names(name)
        LEFT JOIN pg_catalog.pg_attribute a ON a.attrelid=to_regclass(
            split_part(name,'.',1)||'.'||split_part(name,'.',2))
            AND a.attname=split_part(name,'.',3) AND a.attnum>0 AND NOT a.attisdropped
    ), edges AS (
        SELECT d.refclassid,d.refobjid,d.refobjsubid,
               CASE WHEN mapped.ev_class IS NULL THEN d.classid ELSE 'pg_catalog.pg_class'::regclass END AS classid,
               coalesce(mapped.ev_class,d.objid) AS objid,
               CASE WHEN mapped.ev_class IS NULL THEN d.objsubid ELSE 0 END AS objsubid
        FROM pg_catalog.pg_depend d
        LEFT JOIN pg_catalog.pg_rewrite mapped ON d.classid='pg_catalog.pg_rewrite'::regclass
            AND mapped.oid=d.objid AND mapped.rulename='_RETURN'
        UNION ALL
        SELECT 'pg_catalog.pg_class'::regclass,inhparent,0,'pg_catalog.pg_class'::regclass,inhrelid,0
        FROM pg_catalog.pg_inherits
    ), dependents(candidate,classid,objid,objsubid) AS (
        SELECT * FROM roots WHERE objid IS NOT NULL
        UNION
        SELECT parent.candidate,e.classid,e.objid,e.objsubid
        FROM dependents parent
        JOIN edges e ON (e.refclassid,e.refobjid)=(parent.classid,parent.objid)
            AND (parent.objsubid=0 OR parent.objsubid=e.refobjsubid)
        LEFT JOIN pg_catalog.pg_class relation ON parent.classid='pg_catalog.pg_class'::regclass
            AND relation.oid=parent.objid
        WHERE relation.relkind IN ('r','p','v','m','f') OR parent.classid='pg_catalog.pg_proc'::regclass
    ), root_acls AS (
        SELECT r.candidate,a.grantor,a.grantee,a.privilege_type,a.is_grantable
        FROM roots r
        JOIN pg_catalog.pg_class c ON r.classid='pg_catalog.pg_class'::regclass AND r.objid=c.oid
        LEFT JOIN pg_catalog.pg_attribute col ON (col.attrelid,col.attnum)=(r.objid,r.objsubid)
        CROSS JOIN LATERAL aclexplode(CASE WHEN r.objsubid=0 THEN coalesce(c.relacl,acldefault('r',c.relowner))
                                          ELSE col.attacl END) a
        UNION ALL
        SELECT r.candidate,a.grantor,a.grantee,a.privilege_type,a.is_grantable
        FROM roots r
        JOIN pg_catalog.pg_proc p ON r.classid='pg_catalog.pg_proc'::regclass AND r.objid=p.oid
        CROSS JOIN LATERAL aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
    )
    SELECT
        (SELECT jsonb_object_agg(candidate,objid IS NOT NULL) FROM roots) AS candidates,
        coalesce((SELECT jsonb_agg(to_jsonb(d) ORDER BY d.candidate,d.object_type,d.identity) FROM (
            SELECT DISTINCT roots.candidate,description.type AS object_type,description.identity
            FROM roots JOIN dependents refs USING (candidate)
            CROSS JOIN LATERAL pg_identify_object(refs.classid,refs.objid,refs.objsubid) description
            WHERE (roots.classid,roots.objid,roots.objsubid)<>(refs.classid,refs.objid,refs.objsubid)
        ) d),'[]'::jsonb) AS dependents,
        coalesce((SELECT jsonb_agg(to_jsonb(g) ORDER BY g.candidate,g.grantee,g.grantor,g.privilege,g.grantable)
            FROM (SELECT candidate,pg_get_userbyid(grantor) AS grantor,
                         CASE WHEN grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(grantee) END AS grantee,
                         privilege_type AS privilege,is_grantable AS grantable FROM root_acls) g),'[]'::jsonb)
            AS direct_grants
"""


def rows(conn, query, parameters=()):
    return conn.execute(query, parameters).fetchall()


def retirement_inventory(conns):
    results = {}
    for slot, conn in conns.items():
        tables = CONTROL_HISTORY if slot == "control" else DOMAIN_HISTORY
        if slot == "home":
            tables += HOME_HISTORY
        routines, columns = ((), ()) if slot == "control" else (DOMAIN_ROUTINES, SOURCE_HISTORY)
        results[slot] = conn.execute(RETIREMENT_CATALOGUE, (list(tables), list(routines), list(columns))).fetchone()
    return results


def control_fingerprints(conn, schema="public"):
    statement = sql.SQL("""
        SELECT count(*) AS count,
            encode(sha256(convert_to(coalesce(string_agg(
                encode(sha256(convert_to(to_jsonb(archived_row)::text,'UTF8')),'hex'),
                '' ORDER BY archived_row.{}::text COLLATE "C"),''),'UTF8')),'hex') AS sha256
        FROM {} AS archived_row
    """)
    return {table: conn.execute(statement.format(sql.Identifier(key), sql.Identifier(schema, table))).fetchone()
            for table, key in CONTROL_KEYS.items()}


def running_reconciliations(conn):
    return rows(conn, """
        SELECT id::text,started_at,finished_at,processed FROM public.sync_runs
        WHERE status='running' ORDER BY started_at,id
    """)


def inventory(rows, state_key="state"):
    digest = hashlib.sha256()
    for row in rows:
        digest.update((json.dumps(row, sort_keys=True, default=str) + "\n").encode())
    return {"count": len(rows), "states": dict(Counter(row[state_key] for row in rows if state_key in row)),
            "sha256": digest.hexdigest()}


def legacy(control, domain, name):
    dispatches = rows(control, """
        SELECT idempotency_key,project_id,pipeline_id,pif_run_id,prepared_sources,state,error_code,snapshot_fingerprint
        FROM public.pif_dispatches WHERE domain_id=%s ORDER BY idempotency_key
    """, (name,))
    outbox = rows(control, """
        SELECT idempotency_key,paperless_id,state,attempts,error_code,
               payload->>'content_fingerprint' AS fingerprint,payload->>'metadata_revision' AS metadata_revision,
               (payload->>'route_revision')::int AS route_revision,payload->>'processing_profile' AS processing_profile
        FROM public.outbox WHERE domain_id=%s ORDER BY idempotency_key
    """, (name,))
    receipts = rows(domain, "SELECT namespace,generation::text,delivery_id FROM public.pif_receipts ORDER BY namespace")
    runs = rows(domain, """
        SELECT pif_run_id,paperless_id,source_fingerprint,metadata_revision,model_revision,processor_release,state
        FROM ingestion.ai_runs ORDER BY pif_run_id
    """)
    bound_runs = {row["pif_run_id"] for row in dispatches}
    return {
        "dispatches": inventory(dispatches), "outbox": inventory(outbox),
        "receipts": inventory(receipts), "index_runs": inventory(runs),
        "dispatches_for_review": [row for row in dispatches if row["state"] in OPEN_DISPATCH],
        "outbox_for_review": [row for row in outbox if row["state"] in OPEN_OUTBOX],
        "pending_runs_without_dispatch": [row for row in runs if row["state"] == "pending"
                                          and row["pif_run_id"] not in bound_runs],
        # Preserve opaque receipt identifiers without inferring which dispatch wrote them.
        "receipt_refs": receipts,
    }


def registered(control, domain, name):
    catalogue = rows(control, """
        SELECT paperless_id,state,fingerprint,metadata_revision,index_batch_id::text
        FROM public.document_routes WHERE domain_id=%s ORDER BY paperless_id
    """, (name,))
    canonical = rows(domain, """
        SELECT s.paperless_id,s.state,s.id::text AS source_id,s.paperless_version_id,s.route_revision,
               s.content_fingerprint AS fingerprint,s.metadata_revision,s.model_key,
               s.indexed_profile AS processing_profile,s.index_batch_id::text,
               coalesce((s.paperless_version_id,s.content_fingerprint,s.metadata_revision,s.route_revision,
                         s.model_key,s.indexed_profile) =
                        (p.paperless_version_id,p.content_fingerprint,p.metadata_revision,p.route_revision,
                         p.model_key,p.processing_profile)
                        AND p.chunk_count = (SELECT count(*) FROM ingestion.index_chunks c WHERE c.batch_id=p.batch_id)
                        AND p.record_count = (SELECT count(*) FROM ingestion.index_documentary_records r
                                              WHERE r.batch_id=p.batch_id),false) AS matches_publication,
               p.candidate_load_id
        FROM documents.sources AS s
        LEFT JOIN ingestion.index_publications AS p ON (p.batch_id,p.source_id) = (s.index_batch_id,s.id)
        ORDER BY s.paperless_id
    """)
    return ({row["paperless_id"]: row for row in catalogue}, {row["paperless_id"]: row for row in canonical})


def expectations(history, catalogue, canonical):
    for kind, entries in (("catalogue", catalogue), ("canonical", canonical)):
        for row in entries.values():
            if row["state"] in {"active", "pending"}:
                yield {"origin": kind, **row}
    for row in history["outbox_for_review"]:
        yield {"origin": "outbox", **row}
    for row in history["dispatches_for_review"]:
        for source in row["prepared_sources"]:
            yield {"origin": "dispatch", "pif_run_id": row["pif_run_id"], **source}
    for row in history["pending_runs_without_dispatch"]:
        yield {"origin": "index_run", **row, "fingerprint": row["source_fingerprint"]}


def verified_observations(domain, name, binding, baseline_load):
    load = binding["last_paperless_scan_load_id"]
    if not load or load == baseline_load or binding["last_paperless_scan_route_revision"] != binding["route_revision"]:
        return None, {}
    if not domain.execute("SELECT to_regclass('pdkp_models.paperless_current_scan') AS relation").fetchone()["relation"]:
        return None, {}
    scans = rows(domain, """
        SELECT scan_id,scan_load_id,route_revision,processing_profile,policy_sha256,observed_at
        FROM pdkp_models.paperless_current_scan
        WHERE domain_id=%s AND scan_load_id=%s AND route_revision=%s AND observed_at=%s
    """, (name, load, binding["route_revision"], binding["last_paperless_scan_at"]))
    if len(scans) != 1:
        return None, {}
    scan = scans[0]
    observations = rows(domain, """
        SELECT paperless_id,status,paperless_version_id,content_fingerprint AS fingerprint,metadata_revision,
               route_revision,processing_profile
        FROM pdkp_models.paperless_current_routes
        WHERE domain_id=%s AND scan_load_id=%s AND scan_id=%s AND policy_sha256=%s AND route_revision=%s
    """, (name, load, scan["scan_id"], scan["policy_sha256"], scan["route_revision"]))
    indexed = {row["paperless_id"]: row for row in observations}
    if len(indexed) != len(observations):
        raise ValueError("Cutover inventory contains duplicate current observations")
    return scan, indexed


def compare(prior, scan, observation, route, source):
    if scan is None:
        return "awaiting_verified_scan"
    if observation is None:
        return "missing_observation"
    if prior.get("source_id") and prior["source_id"] != source.get("source_id"):
        return "source_identity_changed"
    if observation["status"] == "revoked":
        if (not route or (route["state"] == "revoked" and route["index_batch_id"] is None)) and (
            not source or source["state"] == "revoked"
        ):
            return "revocation_recorded"
        return "revocation_incomplete"
    if observation["status"] != "ready":
        return "awaiting_indexable_source"
    revision = ("fingerprint", "metadata_revision", "paperless_version_id", "route_revision", "processing_profile")
    if (source.get("state") != "active" or route.get("state") != "active"
            or not source.get("matches_publication") or route["index_batch_id"] != source["index_batch_id"]
            or any(source[key] != observation[key] for key in revision)
            or any(route[key] != observation[key] for key in revision[:2])):
        return "publication_incomplete"
    if not prior.get("fingerprint") or not prior.get("metadata_revision") or any(
        prior.get(key) is not None and prior[key] != source[key] for key in revision
    ):
        return "revision_requires_review"
    return "generation_matches"


def verified_drive_archive(payload, release, evidence_sha, run, approved_folder):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", approved_folder) or approved_folder == "root":
        raise ValueError("The cutover must identify the approved Drive folder")
    audit = json.loads(payload)
    completed = audit.get("current_receipts_completed_in_run")
    counts = audit.get("counts", {})
    if ((audit.get("version"), audit.get("environment"), audit.get("release"), audit.get("status"))
            != (2, "production", release, "PASS") or audit.get("issues") != []
            or run.get("run_type") != "scheduled" or not run.get("dag_run_id")
            or audit.get("dag_run_id") != run["dag_run_id"] or audit.get("evidence_sha256") != evidence_sha
            or audit.get("folder_id_sha256") != hashlib.sha256(approved_folder.encode()).hexdigest()
            or not SHA256.fullmatch(audit.get("snapshot_sha256", ""))
            or type(completed) is not int or type(counts.get("eligible")) is not int
            or not 1 <= completed <= counts["eligible"] or counts["eligible"] != counts.get("verified_current")):
        raise ValueError("The Drive audit must verify the approved folder and selected production run")
    return {"sha256": hashlib.sha256(payload).hexdigest(), "snapshot_sha256": audit["snapshot_sha256"],
            "dag_run_id": run["dag_run_id"], "current_receipts_completed_in_run": completed}


def reviewed_production_runs(release, endpoints, production):
    evidence_bytes, deployment_bytes = production["evidence"], production["deployment"]
    approved = production["approved_sources"]
    evidence, receipt = json.loads(evidence_bytes), json.loads(deployment_bytes)
    deployment_sha = hashlib.sha256(deployment_bytes).hexdigest()
    project = check_deployment(receipt, release)
    if (evidence["version"] != 1 or evidence["environment"] != "production" or evidence["release"] != release
            or evidence["manager_commit"] != receipt["manager_commit"]
            or evidence["deployment_receipt_sha256"] != deployment_sha or set(evidence["dags"]) != set(DAGS)
            or set(approved) != set(DOMAINS)):
        raise ValueError("The production evidence and approved sources must belong to this cutover and deployment")
    for domain in DOMAINS:
        for slot, role in ((domain, "inventory"), (domain, "activate"), ("control", "index_control")):
            binding = reviewed_binding(project, "connection", f"pdkp_{domain}_{role}")
            endpoint = endpoints[slot]
            if (endpoint.get("hostaddr") or (endpoint["host"], endpoint["port"], endpoint["dbname"])
                    != (binding["host"], str(binding["port"]), binding["schema"])):
                raise ValueError("The audit endpoints differ from the selected production deployment")
    evidence_sha = hashlib.sha256(evidence_bytes).hexdigest()
    drive = verified_drive_archive(production["drive_audit"], release, evidence_sha, evidence["dags"][DRIVE_DAG],
                                   production["approved_drive_folder_id"])
    return evidence["dags"], approved, {"sha256": evidence_sha, "deployment_receipt_sha256": deployment_sha,
                                        "drive_audit": drive}


def verified_production_publication(domain, name, binding, catalogue, canonical, runs, approved):
    document, version = (approved[name][key] for key in ("paperless_id", "paperless_version_id"))
    if any(type(value) is not int or value < 1 for value in (document, version)):
        raise ValueError("Each approved production source requires its Paperless document and revision IDs")
    run = runs[INDEX[name]]
    starts, ends = (datetime.fromisoformat(run[key]) for key in ("start_date", "end_date"))
    loads = run["route_load_ids"]
    if (run["run_type"] != "asset_triggered" or not run["dag_run_id"]
            or type(run["route_event_id"]) is not int or run["route_event_id"] < 1
            or starts.utcoffset() is None or ends.utcoffset() is None or starts > ends
            or not isinstance(loads, list) or not loads
            or any(not isinstance(load, str) or not LOAD_ID.fullmatch(load) for load in loads)):
        raise ValueError("The production review requires a valid index run and its verified route loads")
    route, source = catalogue.get(document, {}), canonical.get(document, {})
    if (route.get("state") != "active" or source.get("state") != "active" or not source.get("matches_publication")
            or source["paperless_version_id"] != version or source["route_revision"] != binding["route_revision"]
            or any(route[key] != source[key] for key in ("index_batch_id", "fingerprint", "metadata_revision"))):
        raise ValueError(f"{name}: the approved Paperless revision is not active in both catalogue and index")
    batch = source["index_batch_id"]
    matching = [item for item in run["index_publications"] if item["batch_id"] == batch
                and item["candidate_load_id"] == source["candidate_load_id"]]
    if len(matching) != 1 or not batch or str(UUID(batch)) != batch:
        raise ValueError(f"{name}: no unique event for the active approved publication in the selected run")
    published = rows(domain, """
        SELECT p.batch_id::text,p.candidate_load_id,s._dlt_load_id AS scan_load_id,
               p.published_at,p.chunk_count,p.record_count
        FROM ingestion.index_publications p
        JOIN pdkp_raw.paperless_scans s ON s.scan_id::text=p.scan_id::text
        JOIN pdkp_raw._dlt_loads inventory ON inventory.load_id=s._dlt_load_id AND inventory.status=0
        JOIN pdkp_index_raw._dlt_loads candidates ON candidates.load_id=p.candidate_load_id AND candidates.status=0
        WHERE p.batch_id=%s AND p.candidate_load_id=%s AND p.published_at BETWEEN %s AND %s
          AND s.domain_id=%s AND s.route_revision=p.route_revision AND s.processing_profile=p.processing_profile
          AND s._dlt_load_id=ANY(%s) AND s.observed_at<=p.published_at
    """, (batch, source["candidate_load_id"], starts, ends, name, loads))
    if len(published) != 1:
        raise ValueError(f"{name}: publication does not match the committed loads and interval of the selected run")
    return {**published[0], "paperless_id": document, "paperless_version_id": version,
            "fingerprint": source["fingerprint"], "metadata_revision": source["metadata_revision"],
            "dag_run_id": run["dag_run_id"], "route_event_id": run["route_event_id"],
            "publication_event_id": matching[0]["asset_event_id"]}


def build_report(release, dsns, baseline=None, *, production=None):
    if not RELEASE.fullmatch(release) or set(dsns) != {"control", *DOMAINS}:
        raise ValueError("Expected the approved PDKP release and explicit catalogue, home and personal DSNs")
    endpoints = {}
    for slot, dsn in dsns.items():
        params = reviewed_connection(dsn)
        endpoints[slot] = {key: params[key] for key in ("host", "hostaddr", "port", "dbname") if key in params}
    names = {slot: endpoint["dbname"] for slot, endpoint in endpoints.items()}
    if (len(set(names.values())) != len(names)
            or any(not DATABASE_NAME.fullmatch(name) or name in {"postgres", "template0", "template1", "paperless"}
                   for name in names.values())):
        raise ValueError("Cutover evidence requires three distinct knowledge databases")
    if baseline is not None and (baseline["version"], baseline["phase"], baseline["release"], baseline["databases"]) != (
        1, "baseline", release, endpoints
    ):
        raise ValueError("The baseline does not belong to this cutover and database mapping")

    report = {"version": 1, "phase": "baseline" if baseline is None else "comparison", "release": release,
              "databases": endpoints, "captured_at": datetime.now(UTC).isoformat(), "domains": {}}
    if production is not None:
        if baseline is None:
            raise ValueError("Production evidence belongs to the comparison with the frozen baseline")
        runs, approved, report["production_evidence"] = reviewed_production_runs(release, endpoints, production)
    with ExitStack() as stack:
        conns = {slot: stack.enter_context(connection(dsn)) for slot, dsn in dsns.items()}
        for slot, conn in conns.items():
            conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            conn.execute("SET LOCAL row_security = off")  # Refuse incomplete views through RLS.
            conn.execute("SET LOCAL TIME ZONE 'UTC'")
            conn.execute("SET LOCAL search_path = pg_catalog")
            if conn.execute("SELECT current_database() AS name").fetchone()["name"] != names[slot]:
                raise ValueError("Connected to a different cutover database")
        control = conns["control"]
        bindings = {row["id"]: row for row in rows(control, """
            SELECT id,database_name,enabled,route_revision,last_paperless_scan_at,last_paperless_scan_load_id,
                   last_paperless_scan_route_revision FROM public.domains WHERE id IN ('home','personal')
        """)}
        report["control_history"] = control_fingerprints(control)
        report["running_reconciliations"] = running_reconciliations(control)
        if baseline is not None:
            report["control_history_unchanged"] = report["control_history"] == baseline.get("control_history")
        for name in DOMAINS:
            binding = bindings.get(name)
            if not binding or not binding["enabled"] or binding["database_name"] != names[name]:
                raise ValueError("A database is outside its enabled catalogue domain")
            domain = conns[name]
            history = legacy(control, domain, name)
            catalogue, canonical = registered(control, domain, name)
            result = {"scan_load_id": binding["last_paperless_scan_load_id"], "legacy": history}
            report["domains"][name] = result
            if baseline is None:
                result["sources"] = list(expectations(history, catalogue, canonical))
                continue
            before = baseline["domains"][name]
            scan, observations = verified_observations(domain, name, binding, before["scan_load_id"])
            result["verified_scan"] = scan
            if production is not None:
                result["production_publication"] = verified_production_publication(
                    domain, name, binding, catalogue, canonical, runs, approved,
                )
            result["legacy_unchanged"] = {key: history[key] == before["legacy"][key]
                                          for key in ("dispatches", "outbox", "receipts", "index_runs")}
            result["sources"] = []
            for prior in before["sources"]:
                source_id = prior["paperless_id"]
                route, source = catalogue.get(source_id, {}), canonical.get(source_id, {})
                observation = observations.get(source_id)
                result["sources"].append({"baseline": prior, "observation": observation, "route": route,
                                          "canonical": source, "status": compare(prior, scan, observation, route, source)})
        report["retirement_catalogue"] = retirement_inventory(conns)
    return report


def write_report(output, report):
    with TemporaryDirectory(dir=output.parent) as directory:
        pending = Path(directory) / "report.json"
        with os.fdopen(os.open(pending, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as stream:
            json.dump(report, stream, sort_keys=True, default=str)
            stream.write("\n")
        publish_file(pending, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path, help="Private JSON with release and database DSN environment names")
    parser.add_argument("output", type=Path, help="New private report file")
    parser.add_argument("--baseline", type=Path, help="Private report captured before activating Airflow")
    parser.add_argument("--production-evidence", type=Path, help="Airflow and Marquez evidence for the selected PROD runs")
    parser.add_argument("--deployment-receipt", type=Path, help="Effective PROD deployment receipt from the Manager")
    parser.add_argument("--drive-audit", type=Path, help="Verified archive coverage for the same PROD Drive run")
    args = parser.parse_args()
    try:
        manifest = json.loads(args.manifest.read_text())
        production = None
        if any((args.production_evidence, args.deployment_receipt, args.drive_audit)):
            if not all((args.production_evidence, args.deployment_receipt, args.drive_audit)):
                raise ValueError("Provide the production evidence, deployment receipt and Drive audit together")
            production = {
                "evidence": args.production_evidence.read_bytes(),
                "deployment": args.deployment_receipt.read_bytes(),
                "drive_audit": args.drive_audit.read_bytes(),
                "approved_sources": manifest["approved_sources"],
                "approved_drive_folder_id": manifest["approved_drive_folder_id"],
            }
        if args.baseline:
            baseline_bytes = args.baseline.read_bytes()
            baseline = json.loads(baseline_bytes)
        else:
            baseline = None
        report = build_report(manifest["release"], {slot: os.environ[var] for slot, var in manifest["databases"].items()},
                              baseline, production=production)
        if args.baseline:
            report["baseline_sha256"] = hashlib.sha256(baseline_bytes).hexdigest()
        write_report(args.output, report)
    except Exception as error:
        print(f"Cutover report failed ({type(error).__name__})", file=sys.stderr)
        return 1
    counts = {name: {"sources": dict(Counter(row.get("status", "captured") for row in result["sources"])),
                     "dispatches_for_review": len(result["legacy"]["dispatches_for_review"]),
                     "verified_scan": result.get("verified_scan") is not None}
              for name, result in report["domains"].items()}
    print(json.dumps({"phase": report["phase"], "domains": counts,
                      "running_reconciliations": len(report["running_reconciliations"]),
                      "report_sha256": file_digest(args.output)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
