"""Consistent, encrypted application snapshots. Caller must quiesce all writers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict

MAGIC = b"PDKP1"


def file_digest(path: Path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def key_bytes(path: Path):
    if path.stat().st_mode & 0o077:
        raise ValueError("Encryption key must be mode 0600")
    key = bytes.fromhex(path.read_text().strip())
    if len(key) != 32:
        raise ValueError("Use a 32-byte random key encoded as hex")
    return key


def encrypt(source: Path, target: Path, key: bytes):
    iv = os.urandom(12)
    enc = Cipher(algorithms.AES(key), modes.GCM(iv)).encryptor()
    with source.open("rb") as src, target.open("xb") as dst:
        os.chmod(target, 0o600)
        dst.write(MAGIC + iv)
        for block in iter(lambda: src.read(1024 * 1024), b""):
            dst.write(enc.update(block))
        dst.write(enc.finalize())
        dst.write(enc.tag)


def decrypt(source: Path, target: Path, key: bytes, *, expected_sha256: str | None = None):
    with source.open("rb") as src:
        header = src.read(len(MAGIC) + 12)
        remaining = os.fstat(src.fileno()).st_size - len(header) - 16
        if len(header) != len(MAGIC) + 12 or remaining < 0:
            raise ValueError("Truncated archive")
        if not header.startswith(MAGIC):
            raise ValueError("Invalid backup header")
        src.seek(len(header) + remaining)
        tag = src.read(16)
        if len(tag) != 16 or src.read(1):
            raise ValueError("Archive size changed while opening")
        dec = Cipher(algorithms.AES(key), modes.GCM(header[len(MAGIC):], tag)).decryptor()
        digest = hashlib.sha256(header) if expected_sha256 is not None else None
        src.seek(len(header))
        with target.open("xb") as dst:
            os.chmod(target, 0o600)
            while remaining:
                block = src.read(min(1024 * 1024, remaining))
                if not block:
                    raise ValueError("Truncated archive")
                if digest is not None:
                    digest.update(block)
                dst.write(dec.update(block))
                remaining -= len(block)
            dst.write(dec.finalize())  # Authenticates before any extraction/restore.
            if digest is not None:
                digest.update(tag)
                if digest.hexdigest() != expected_sha256:
                    raise ValueError("Encrypted archive does not match the reviewed SHA-256")


def pg_environment(dsn, *, isolated=False):
    params = conninfo_to_dict(dsn)
    env = {name: value for name, value in os.environ.items() if not isolated or not name.startswith("PG")}
    for key, name in {
        "host": "PGHOST",
        "hostaddr": "PGHOSTADDR",
        "port": "PGPORT",
        "user": "PGUSER",
        "password": "PGPASSWORD",
        "dbname": "PGDATABASE",
        "sslmode": "PGSSLMODE",
        "sslrootcert": "PGSSLROOTCERT",
        "sslcert": "PGSSLCERT",
        "sslkey": "PGSSLKEY",
        "connect_timeout": "PGCONNECT_TIMEOUT",
        "application_name": "PGAPPNAME",
    }.items():
        if key in params:
            env[name] = params[key]
    return env


def snapshot(
    output: Path,
    key_path: Path,
    databases: dict[str, str],
    files: dict[str, Path],
    *,
    quiesced: bool,
    pg_container: str | None = None,
    preserve_privileges: bool = False,
):
    if not quiesced:
        raise ValueError("Stop Paperless, indexers and Knowledge API writes before snapshot")
    if any(not name.replace("_", "").isalnum() for name in databases | files):
        raise ValueError("Invalid backup member name")
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    for path in files.values():
        if output.resolve().is_relative_to(path.resolve()):
            raise ValueError("Snapshot output cannot be inside a source directory")
    with tempfile.TemporaryDirectory(prefix=".snapshot-", dir=output) as temporary:
        root = Path(temporary)
        privileges = [] if preserve_privileges else ["--no-owner", "--no-acl"]
        for name, dsn in databases.items():
            command = ["pg_dump", "--format=custom", *privileges]
            if pg_container:
                command = [
                    "docker",
                    "exec",
                    pg_container,
                    "pg_dump",
                    "-U",
                    "postgres",
                    "-d",
                    name,
                    "--format=custom",
                    *privileges,
                ]
            with (root / f"{name}.dump").open("wb") as stream:
                subprocess.run(
                    command,
                    env=pg_environment(dsn, isolated=preserve_privileges),
                    stdout=stream,
                    stderr=subprocess.PIPE,
                    check=True,
                    timeout=600,
                )
        for name, path in files.items():
            if not path.exists() or path.is_symlink():
                raise ValueError(f"Missing/unsafe required backup path: {name}")
            if path.is_dir():
                if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in path.rglob("*")):
                    raise ValueError("Backup directories require regular files and directories")
                shutil.copytree(path, root / name)
            elif path.is_file():
                shutil.copy2(path, root / name)
            else:
                raise ValueError(f"Backup member is not a regular file or directory: {name}")
        manifest = {str(p.relative_to(root)): file_digest(p) for p in root.rglob("*") if p.is_file()}
        (root / "manifest.json").write_text(json.dumps({"version": 1, "files": manifest}, indent=2))
        archive = root / "snapshot.tar"
        members = list(root.iterdir())
        with tarfile.open(archive, "w") as tar:
            for member in members:
                tar.add(member, arcname=member.name)
        target = output / ("pdkp-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".enc")
        encrypted = root / "snapshot.enc"
        encrypt(archive, encrypted, key_bytes(key_path))
        publish_file(encrypted, target)
    return target


def publish_file(source: Path, target: Path):
    """Publish a durable file on the same filesystem without overwriting a receipt."""
    with source.open("rb") as stream:
        os.fsync(stream.fileno())
    os.link(source, target)
    directory = os.open(target.parent, os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def unpack(archive: Path, key_path: Path, destination: Path, *, expected_sha256: str | None = None,
           verify_contents=None):
    if destination.exists():
        raise ValueError("Restore destination must not exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        tar_path = Path(temp) / "snapshot.tar"
        decrypt(archive, tar_path, key_bytes(key_path), expected_sha256=expected_sha256)
        stage = Path(temp) / "verified"
        stage.mkdir(mode=0o700)
        with tarfile.open(tar_path) as tar:
            seen = set()
            for member in tar.getmembers():
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError("Unsafe archive member")
                path = (stage / member.name).resolve()
                if not path.is_relative_to(stage.resolve()) or path == stage:
                    raise ValueError("Archive traversal rejected")
                if path in seen:
                    raise ValueError("Duplicate archive member")
                seen.add(path)
            tar.extractall(stage, filter="data")
        manifest = json.loads((stage / "manifest.json").read_text())
        actual = {
            str(p.relative_to(stage)): file_digest(p)
            for p in stage.rglob("*")
            if p.is_file() and p != stage / "manifest.json"
        }
        if manifest["version"] != 1 or actual != manifest["files"]:
            raise ValueError("Backup integrity mismatch")
        if verify_contents is not None:
            verify_contents(stage)
        shutil.move(stage, destination)
    return destination


def copy_offsite(archive: Path, destination: Path, *, expected_sha256=None):
    """Require a different filesystem, then verify an atomic encrypted copy."""
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    if destination.stat().st_dev == archive.stat().st_dev:
        raise ValueError("Offsite copy requires a separate mounted filesystem")
    target = destination / archive.name
    if target.exists():
        raise FileExistsError("Offsite target already exists")
    with tempfile.TemporaryDirectory(prefix=".copy-", dir=destination) as directory:
        temporary = Path(directory) / archive.name
        shutil.copyfile(archive, temporary)
        temporary.chmod(0o600)
        if (expected_sha256 or file_digest(archive)) != file_digest(temporary):
            raise ValueError("Offsite copy failed checksum verification")
        publish_file(temporary, target)
    return target


def retain(directory: Path, count: int):
    if count < 1:
        raise ValueError("Retain at least one backup")
    candidates = sorted(
        p for p in directory.iterdir() if p.is_file() and re.fullmatch(r"pdkp-\d{8}T\d{12}Z\.enc", p.name)
    )
    for old in candidates[:-count]:
        old.unlink()


def restore_new_databases(directory: Path, admin_dsn: str, prefix="restore_"):
    """Create new databases only. Never overwrites, drops, or restores into existing DBs."""
    if not re.fullmatch(r"restore_[a-z0-9_]*", prefix):
        raise ValueError("Restore database prefix must begin restore_")
    dumps = sorted(directory.glob("*.dump"))
    if not dumps:
        raise ValueError("No verified database dumps")
    names = {path: prefix + path.stem for path in dumps}
    if any(not re.fullmatch(r"restore_[a-z0-9_]{1,54}", name) for name in names.values()):
        raise ValueError("Unsafe restore target")
    return restore_database_set(names, admin_dsn)


def restore_database_set(names: dict[Path, str], admin_dsn: str, *, target_cluster: str | None = None,
                         preserve_privileges: bool = False):
    """Restore verified archives into fresh databases with optional cluster pinning."""
    if not names or len(set(names.values())) != len(names) or any(
        not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", name) for name in names.values()
    ):
        raise ValueError("Unsafe restore database set")
    if preserve_privileges and target_cluster is None:
        raise ValueError("Restoring database ownership and grants requires an approved isolated cluster")
    params = conninfo_to_dict(admin_dsn)
    if preserve_privileges:
        for path, name in names.items():
            listing = subprocess.run(["pg_restore", "--list", str(path)], check=True, capture_output=True,
                                     text=True, timeout=60, env={**os.environ, "LC_ALL": "C"})
            archived = re.findall(r"^;\s+dbname:\s+([^\n]+)$", listing.stdout, flags=re.MULTILINE)
            if archived != [name]:
                raise ValueError("The archived database name does not match the verified recovery receipt")
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        if target_cluster is not None:
            actual = conn.execute("SELECT system_identifier::text FROM pg_catalog.pg_control_system()").fetchone()[0]
            if actual != target_cluster:
                raise ValueError("Restore target is not the authorized PostgreSQL cluster")
            if conn.info.hostaddr:
                params["hostaddr"] = conn.info.hostaddr
        existing = {
            r[0]
            for r in conn.execute(
                "SELECT datname FROM pg_database WHERE datname=ANY(%s)", (list(names.values()),)
            )
        }
        if existing:
            raise ValueError("Restore requires entirely NEW database names")
        if not preserve_privileges:
            for name in names.values():
                conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
                conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
    options = ["--create"] if preserve_privileges else ["--no-owner", "--no-acl"]
    for path, name in names.items():
        database = params["dbname"] if preserve_privileges else name
        env = pg_environment(psycopg.conninfo.make_conninfo(**{**params, "dbname": database}),
                             isolated=target_cluster is not None)
        subprocess.run(
            ["pg_restore", "--exit-on-error", *options, "-d", database, str(path)],
            env=env,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=600,
        )
    return list(names.values())
