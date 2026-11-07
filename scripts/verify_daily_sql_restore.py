"""Restore the final snapshot once, in new DBs on the existing QA cluster.

Compare native data-only SQL from the original dumps with pg_dump of the real
restored PostgreSQL tables, using per-table row multisets/sequence hashes. No
private SQL rows leave this host. Live production changes do not distort proof.
"""

import hashlib
import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge.backup import file_digest, pg_environment, restore_new_databases, unpack
from scripts.daily_production_backup import BACKUPS, database_plan, durable_json
from scripts.lab_databases import LAB_ADMIN
from scripts.production_databases import DIRECTORY


def data_hashes(value):
    if len(value) > 128 * 1024 * 1024:
        raise ValueError("Review a larger verification budget explicitly")
    tables, sequences, current, rows = {}, [], None, []
    for line in value.splitlines():
        if current is not None:
            if line == b"\\.":
                assert current not in tables
                tables[current] = {"rows": len(rows), "sha256": hashlib.sha256(b"".join(sorted(rows))).hexdigest()}
                current, rows = None, []
            else:
                rows.append(hashlib.sha256(line).digest())
        elif line.startswith(b"COPY ") and line.endswith(b" FROM stdin;"):
            current = line.decode()
        elif line.startswith(b"SELECT pg_catalog.setval("):
            sequences.append(line)
        elif line.startswith((b"INSERT ", b"SELECT pg_catalog.lo_", b"SELECT pg_catalog.lowrite")):
            raise ValueError("This verifier supports native COPY and sequence data only")
    assert current is None and tables, "Incomplete native data stream"
    return {"tables": tables, "sequences_sha256": hashlib.sha256(b"\n".join(sorted(sequences))).hexdigest()}


def main():
    os.umask(0o077)
    pointer = json.loads((BACKUPS / "latest.private.json").read_text())
    point = Path(pointer["directory"])
    assert point.parent == BACKUPS
    receipt = json.loads((point / "maintenance.private.json").read_text())
    assert receipt["status"] == "PASS" and receipt["offsite_verified"]
    archive = BACKUPS / "encrypted" / receipt["archive"]
    assert file_digest(archive) == receipt["archive_sha256"]
    prior = DIRECTORY / "daily-restore.latest.private.json"
    if prior.exists():
        result = json.loads((Path(json.loads(prior.read_text())["directory"]) / "result.private.json").read_text())
        if result["status"] == "PASS" and result["archive_sha256"] == receipt["archive_sha256"]:
            print(json.dumps({"status": "ALREADY_PASSED", "new_databases_created": False}))
            return
    admin = conninfo_to_dict(LAB_ADMIN)
    assert admin["host"] == "127.0.0.1" and admin["port"] == "55439"
    directory = DIRECTORY / ("daily-restore-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)
    durable_json(prior, {"directory": str(directory)})
    verified = unpack(archive, DIRECTORY / "backup-key.private", directory / "verified")
    sources = database_plan()
    assert {path.stem for path in verified.glob("*.dump")} == set(sources)
    prefix = "restore_daily_" + uuid4().hex[:8] + "_"
    mapping = {name: prefix + name for name in sources}
    durable_json(directory / "intent.private.json", {"archive_sha256": receipt["archive_sha256"], "databases": mapping})
    restored = restore_new_databases(verified, LAB_ADMIN, prefix)
    assert set(restored) == set(mapping.values())
    results = {}
    for name, target in mapping.items():
        dump = verified / (name + ".dump")
        expected = subprocess.run(["pg_restore", "--data-only", "--no-owner", "--no-acl", "--file=-", str(dump)],
                                  capture_output=True, timeout=180, check=True).stdout
        with psycopg.connect(sources[name], connect_timeout=5) as conn:
            source_timezone = conn.execute("SHOW TimeZone").fetchone()[0]
        parameters = {**admin, "dbname": target}
        environment = pg_environment(make_conninfo(**parameters))
        environment["PGTZ"] = source_timezone
        observed = subprocess.run(["pg_dump", "--data-only", "--no-owner", "--no-acl", "--format=plain"],
                                  env=environment, capture_output=True, timeout=180, check=True).stdout
        left, right = data_hashes(expected), data_hashes(observed)
        durable_json(directory / (name + ".hashes.private.json"), {"dump": left, "restored": right})
        assert left == right, "Restored data must match the captured dump, not a later live database"
        results[name] = {"tables": len(left["tables"]), "rows": sum(row["rows"] for row in left["tables"].values()),
                         "row_and_sequence_hashes_match": True}
    assert file_digest(verified / "pif_control_checkpoint") == receipt["checkpoint_sha256"]
    result = {"status": "PASS", "archive_sha256": receipt["archive_sha256"], "databases": results,
              "existing_qa_server_port": 55439, "new_postgresql_server_created": False,
              "native_restore_and_direct_pg_dump": True, "all_dump_rows_and_sequences_match": True,
              "pif_checkpoint_bytes_verified": True, "restored_pif_jobs_executed": False,
              "production_databases_or_originals_modified": False,
              "paperless_web_restore_not_repeated": True, "native_pif_restore": "OWNER_COORDINATED_SEPARATELY"}
    durable_json(directory / "result.private.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        durable_json(DIRECTORY / "daily-restore-error.private.json", {"error_type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
