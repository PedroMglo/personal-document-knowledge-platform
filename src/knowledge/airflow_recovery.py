"""Capture and restore one fenced PDKP application recovery point."""

import json
import os
import re
import subprocess
from contextlib import ExitStack
from datetime import UTC, datetime
from itertools import chain, combinations
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from .backup import MAGIC, copy_offsite, file_digest, publish_file, restore_database_set, snapshot, unpack

V1_MEMBERS = {"configuration", "paperless_media", "paperless_data", "paperless_consume", "paperless_export"}
AIRFLOW_STATE_VOLUMES = {
    "airflow_drive_state": "pdkp_intake_state",
    "airflow_home_reconcile_state": "pdkp_home_reconcile_state",
    "airflow_home_index_state": "pdkp_home_index_state",
    "airflow_personal_reconcile_state": "pdkp_personal_reconcile_state",
    "airflow_personal_index_state": "pdkp_personal_index_state",
}
AIRFLOW_STATE_MEMBERS = set(AIRFLOW_STATE_VOLUMES)
BROKER = "paperless_broker"
MEMBERS = V1_MEMBERS | AIRFLOW_STATE_MEMBERS | {BROKER}
REQUIRED_RELATIONS = {
    "control": {("public", "domains"), ("public", "document_routes"), ("public", "webhook_hints")},
    "paperless": {("public", "documents_document")},
    "drive_raw": {("pdkp_raw", "_dlt_pipeline_state"), ("pdkp_raw", "drive_inventory")},
    "drive_archive": {("pdkp_archive", "drive_publications")},
    "home": {("pdkp_raw", "_dlt_pipeline_state"), ("documents", "sources"), ("ingestion", "index_publications")},
    "personal": {("pdkp_raw", "_dlt_pipeline_state"), ("documents", "sources"), ("ingestion", "index_publications")},
}
RECEIPT = "pdkp_recovery_receipt"
DATABASE_NAME = re.compile(r"[a-z][a-z0-9_]{0,62}")
CLUSTER_ID = re.compile(r"[0-9]{1,20}")
RELEASE = re.compile(r"[a-f0-9]{40}")
CONNECTION_FIELDS = {"host", "hostaddr", "port", "dbname", "user", "password", "sslmode", "sslrootcert",
                     "sslcert", "sslkey", "connect_timeout", "application_name"}
REQUIRED_CONFIG = {"domains.yaml", "paperless.compose.private.env", "airflow-deployment.json"}
OPTIONAL_CONFIG = {"identities.json", "credentials.private.json", "api.runtime.json", "mcp.runtime.json",
                   "operator-profiles.private.json", "inference-plan.private.json", "inference-compose.private.env",
                   "images.private.json", "airflow-domain-policies.json", "airflow-sources.json"}
PROJECT_DIRECTORY = re.compile(r"[a-z][a-z0-9_-]*")
AOF_SEGMENT = re.compile(r"appendonly\.aof\.([1-9][0-9]*)\.(base\.(?:aof|rdb)|incr\.aof)")


def reviewed_connection(dsn: str) -> dict:
    params = conninfo_to_dict(dsn)
    if (not set(params) <= CONNECTION_FIELDS or not all(params.get(name) for name in ("host", "port", "user", "dbname"))
            or any("," in params.get(name, "") for name in ("host", "hostaddr", "port"))):
        raise ValueError("An explicit, single PostgreSQL endpoint and reviewed connection options are required")
    if not params["host"].startswith("/") and params.get("sslmode") != "verify-full":
        raise ValueError("Remote PostgreSQL recovery connections require authenticated TLS")
    return params


def application_tables(connection) -> list[tuple[str, str, str]]:
    return connection.execute("""
        SELECT n.nspname, c.relname, c.relkind
        FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_namespace AS n ON n.oid=c.relnamespace
        WHERE c.relkind IN ('r','p','m') AND c.relpersistence <> 't'
          AND n.nspname !~ '^pg_' AND n.nspname <> 'information_schema'
        ORDER BY n.nspname, c.relname
    """).fetchall()


def check_configuration(directory: Path, release: str):
    entries = {item.name for item in directory.iterdir()}
    flat = entries - {"tls", "paperless-secrets"}
    if not REQUIRED_CONFIG <= flat <= REQUIRED_CONFIG | OPTIONAL_CONFIG or any(
        not (directory / name).is_file() or (directory / name).is_symlink() for name in flat
    ):
        raise ValueError("Stage only the reviewed PDKP application configuration and recovery references")
    deployment = json.loads((directory / "airflow-deployment.json").read_text())
    if deployment.get("project_id") != "pdkp" or deployment.get("commit_sha") != release:
        raise ValueError("The staged Airflow deployment receipt does not match the captured PDKP release")
    leaves = {}
    if "tls" in entries:
        tls = directory / "tls"
        if not tls.is_dir() or tls.is_symlink():
            raise ValueError("TLS configuration must contain reviewed client identities")
        leaves.update({role: {"ca.crt", "tls.crt", "tls.key"} for role in tls.iterdir()})
    if "paperless-secrets" in entries:
        leaves[directory / "paperless-secrets"] = {"paperless_db_password", "paperless_secret_key"}
    for folder, names in leaves.items():
        if (not folder.is_dir() or folder.is_symlink() or {item.name for item in folder.iterdir()} != names
                or any(not item.is_file() or item.is_symlink() for item in folder.iterdir())):
            raise ValueError("Configuration includes an unexpected credential or TLS file")


def file_inventory(files: dict[str, Path]) -> dict:
    inventory = {}
    for member, directory in files.items():
        for path in chain((directory,), directory.rglob("*")):
            state = path.lstat()
            inventory[member, path.relative_to(directory)] = (
                state.st_dev, state.st_ino, state.st_mode, state.st_size, state.st_mtime_ns, state.st_ctime_ns,
            )
    return inventory


def check_broker(directory: Path):
    aof = directory / "appendonlydir"
    manifest = aof / "appendonly.aof.manifest"
    if not aof.is_dir() or aof.is_symlink() or not manifest.is_file() or manifest.is_symlink():
        raise ValueError("The stopped Paperless broker requires its Valkey AOF manifest")
    active = set()
    base = False
    increment = False
    for line in manifest.read_text(encoding="ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) < 6 or fields[0:5:2] != ["file", "seq", "type"]:
            raise ValueError("Invalid Paperless broker AOF manifest")
        filename, sequence, kind = fields[1:6:2]
        segment = AOF_SEGMENT.fullmatch(filename)
        if not segment or segment[1] != sequence or kind not in {"b", "i", "h"}:
            raise ValueError("Invalid Paperless broker AOF segment identity")
        if kind == "h":
            continue  # Valkey does not replay historical segments.
        path = aof / filename
        is_base = segment[2].startswith("base.")
        if (filename in active or (kind == "b") != is_base or (is_base and base)
                or not path.is_file() or path.is_symlink()):
            raise ValueError("The Paperless broker AOF has missing or conflicting active segments")
        active.add(filename)
        base |= is_base
        increment |= not is_base
    if not increment:
        raise ValueError("The Paperless broker AOF has no active incremental segment")


def coverage(receipt: dict, directory: Path) -> dict[str, Path]:
    version = receipt.get("version")
    if (type(version) is not int or version not in {1, 2} or receipt.get("kind") != "pdkp-airflow-recovery"
            or not RELEASE.fullmatch(receipt["release"]) or set(receipt["slots"]) != set(REQUIRED_RELATIONS)):
        raise ValueError("Unrecognized PDKP recovery receipt")
    databases = receipt["databases"]
    if (set(receipt["slots"].values()) != set(databases) or any(
        not DATABASE_NAME.fullmatch(name) or not CLUSTER_ID.fullmatch(cluster) for name, cluster in databases.items()
    )):
        raise ValueError("The recovery receipt does not identify every required database")
    dumps = {name: directory / f"{name}.dump" for name in databases}
    members = V1_MEMBERS if version == 1 else MEMBERS
    expected = {*members, RECEIPT, "manifest.json", *(path.name for path in dumps.values())}
    if {member.name for member in directory.iterdir()} != expected or any(
        not path.is_file() for path in dumps.values()
    ) or not all((directory / member).is_dir() for member in members):
        raise ValueError("The archive does not contain every required recovery member")
    check_configuration(directory / "configuration", receipt["release"])
    if version == 2:
        check_broker(directory / BROKER)
        maintenance = receipt.get("airflow_maintenance")
        if maintenance is not None and (
            not isinstance(maintenance, dict)
            or maintenance.get("project_id") != "pdkp" or maintenance.get("release") != receipt["release"]
            or maintenance.get("environment") not in {"dev", "prd"}
            or any(not isinstance(maintenance.get(field), str) or not re.fullmatch(r"[a-f0-9]{32}", maintenance[field])
                   for field in ("operation_id", "window_id"))
        ):
            raise ValueError("The recovery receipt has an invalid Airflow maintenance identity")
    return dumps


def capture(output: Path, key: Path, slot_dsns: dict[str, str], files: dict[str, Path], *, release: str,
            quiesced: bool, verify_maintenance=None) -> Path:
    """Use owner-held maintenance for the applications and hold all database write locks through capture."""
    if (not quiesced or set(slot_dsns) != set(REQUIRED_RELATIONS) or set(files) != MEMBERS
            or not RELEASE.fullmatch(release)):
        raise ValueError("A quiesced release and all PDKP recovery members are required")
    if any(not path.is_absolute() or not path.is_dir() or path.is_symlink() for path in files.values()):
        raise ValueError("Use reviewed absolute directories for the quiesced Paperless and Airflow volumes")
    roots = [path.resolve() for path in files.values()]
    if any(left.is_relative_to(right) or right.is_relative_to(left) for left, right in combinations(roots, 2)):
        raise ValueError("Recovery members must identify disjoint volume and configuration roots")
    if any(output.resolve().is_relative_to(path.resolve()) for path in files.values()):
        raise ValueError("Recovery output cannot be inside a captured directory")
    check_configuration(files["configuration"], release)
    check_broker(files[BROKER])
    maintenance = verify_maintenance() if verify_maintenance is not None else None
    slots, endpoints = {}, {}
    for slot, dsn in slot_dsns.items():
        params = reviewed_connection(dsn)
        name = params["dbname"]
        if not DATABASE_NAME.fullmatch(name) or (name in endpoints and endpoints[name] != params):
            raise ValueError("Every database name requires one unambiguous backup identity")
        slots[slot], endpoints[name] = name, params

    output.mkdir(parents=True, mode=0o700, exist_ok=True)
    with TemporaryDirectory(prefix=".airflow-recovery-", dir=output) as temporary:
        scratch = Path(temporary)
        identity = {}
        with ExitStack() as locks:
            probes, dump_dsns = {}, {}
            for name in sorted(endpoints):
                params = endpoints[name]
                connection = locks.enter_context(psycopg.connect(make_conninfo(**params)))
                identity[name] = connection.execute(
                    "SELECT system_identifier::text FROM pg_catalog.pg_control_system()"
                ).fetchone()[0]
                tables = application_tables(connection)
                required = {table for slot, database in slots.items() if database == name
                            for table in REQUIRED_RELATIONS[slot]}
                lockable = {(schema, relation) for schema, relation, kind in tables if kind != "m"}
                if not required <= lockable:
                    raise ValueError("A required PDKP database schema is missing")
                # Materialized views cannot be explicitly locked with LOCK TABLE.
                # Deployment maintenance must also suspend refreshes and DDL.
                relations = sql.SQL(", ").join(sql.SQL("ONLY {}").format(sql.Identifier(*table))
                                                for table in sorted(lockable))
                connection.execute(sql.SQL("LOCK TABLE {} IN SHARE MODE NOWAIT").format(relations))
                if (("ingestion", "index_publications") in required
                        and connection.execute("SELECT 1 FROM ingestion.index_publications LIMIT 1").fetchone()
                        and ("pdkp_index_raw", "_dlt_pipeline_state") not in lockable):
                    raise ValueError("Published index generations require their committed dlt state")
                peer = connection.info.hostaddr
                dump_dsns[name] = make_conninfo(**({**params, "hostaddr": peer} if peer else params))
                probes[name] = connection, tables
            receipt = {"version": 2, "kind": "pdkp-airflow-recovery", "release": release,
                       "captured_at": datetime.now(UTC).isoformat(), "slots": slots, "databases": identity}
            if maintenance is not None:
                receipt["airflow_maintenance"] = maintenance
            metadata = scratch / RECEIPT
            metadata.write_text(json.dumps(receipt))
            file_state = file_inventory(files)
            staged = snapshot(scratch / "ciphertext", key, dump_dsns, {**files, RECEIPT: metadata}, quiesced=True,
                              preserve_privileges=True)
            if file_inventory(files) != file_state:
                raise ValueError("The Paperless files, Airflow state or configuration changed during capture")
            if any(application_tables(connection) != tables for connection, tables in probes.values()):
                raise ValueError("The database schema changed while the recovery point was being captured")
        verified = unpack(staged, key, scratch / "verified")
        coverage(receipt, verified)
        if verify_maintenance is not None and verify_maintenance() != maintenance:
            raise ValueError("Airflow maintenance changed before publishing the archive")
        destination = output / staged.name
        publish_file(staged, destination)
    return destination


def restore(archive: Path, key: Path, directory: Path, admin_dsn: str, *, target_cluster: str,
            release: str, expected_sha256: str | None = None, environment: str | None = None) -> list[str]:
    """Keep the original names so PostgreSQL-backed dlt state can be resumed on a different cluster."""
    reviewed_connection(admin_dsn)
    if not CLUSTER_ID.fullmatch(target_cluster) or not RELEASE.fullmatch(release):
        raise ValueError("The approved isolated target cluster and captured release are required")
    if expected_sha256 is not None and not re.fullmatch(r"[a-f0-9]{64}", expected_sha256):
        raise ValueError("The reviewed archive SHA-256 must be a complete digest")
    if environment not in {None, "dev", "prd"}:
        raise ValueError("Use the approved Airflow environment")
    if environment is not None and expected_sha256 is None:
        raise ValueError("Environment-scoped recovery requires the reviewed archive SHA-256")
    receipt = {}

    def verify_scope(staged):
        receipt.update(json.loads((staged / RECEIPT).read_text()))
        coverage(receipt, staged)
        if target_cluster in receipt["databases"].values() or release != receipt["release"]:
            raise ValueError("Restore requires a separate target cluster and the captured release")
        if environment is not None and (
            receipt["version"] != 2 or (receipt.get("airflow_maintenance") or {}).get("environment") != environment
        ):
            raise ValueError("The authenticated capture belongs to a different Airflow environment")

    verified = unpack(archive, key, directory, expected_sha256=expected_sha256, verify_contents=verify_scope)
    restored = restore_database_set({verified / f"{name}.dump": name for name in receipt["databases"]}, admin_dsn,
                                    target_cluster=target_cluster, preserve_privileges=True)
    if receipt["version"] == 1:
        # Older recovery points always started a new empty broker on restore.
        (verified / BROKER).mkdir(mode=0o700)
    return restored


def copy_to_mount(archive: Path, mount: Path, *, filesystem_uuid: str, project_directory: str,
                  expected_sha256=None) -> Path:
    """Use a pinned descriptor so a disappearing mount cannot redirect writes."""
    parts = project_directory.split("/")
    if (not mount.is_absolute() or mount.resolve() != mount or not filesystem_uuid
            or any(not PROJECT_DIRECTORY.fullmatch(part) for part in parts)):
        raise ValueError("Use the approved mountpoint and a project directory on that filesystem")
    if archive.is_symlink() or not archive.is_file():
        raise ValueError("A regular encrypted recovery archive is required")
    with archive.open("rb") as stream:
        if stream.read(len(MAGIC)) != MAGIC:
            raise ValueError("A regular encrypted recovery archive is required")
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        mount_fd = os.open(mount, flags)
        stack.callback(os.close, mount_fd)
        mount_state = os.fstat(mount_fd)
        confirmation = subprocess.run(
            ["findmnt", "--noheadings", "--raw", "--output", "UUID", "--mountpoint", str(mount)],
            capture_output=True, text=True, timeout=5, check=False,
        )
        if confirmation.returncode or confirmation.stdout.strip() != filesystem_uuid:
            raise ValueError("The approved backup filesystem is unavailable")
        if not os.path.samestat(mount_state, mount.stat()) or mount_state.st_dev == archive.stat().st_dev:
            raise ValueError("The independent backup filesystem changed or shares the source filesystem")
        digest = file_digest(archive)
        if expected_sha256 is not None and expected_sha256 != digest:
            raise ValueError("The recovery archive no longer matches its capture receipt")
        parent_fd = mount_fd
        for part in parts[:-1]:
            parent_fd = os.open(part, flags, dir_fd=parent_fd)
            stack.callback(os.close, parent_fd)
            if os.fstat(parent_fd).st_dev != mount_state.st_dev:
                raise ValueError("The project directory is on an unexpected filesystem")
        try:
            os.mkdir(parts[-1], mode=0o700, dir_fd=parent_fd)
        except FileExistsError:
            pass
        directory_fd = os.open(parts[-1], flags, dir_fd=parent_fd)
        stack.callback(os.close, directory_fd)
        directory_state = os.fstat(directory_fd)
        if directory_state.st_dev != mount_state.st_dev:
            raise ValueError("The project directory is on an unexpected filesystem")
        pinned = Path("/proc/self/fd") / str(directory_fd)
        try:
            copy = copy_offsite(archive, pinned, expected_sha256=digest)
        except FileExistsError:
            copy = pinned / archive.name
        if copy.is_symlink() or not copy.is_file() or file_digest(copy) != digest:
            raise ValueError("The existing independent copy does not match the encrypted recovery point")
        os.fsync(parent_fd)
        if (not os.path.samestat(mount_state, mount.stat())
                or not os.path.samestat(directory_state, (mount / project_directory).lstat())):
            raise ValueError("The verified external copy is on a disconnected filesystem")
    return mount / project_directory / copy.name
