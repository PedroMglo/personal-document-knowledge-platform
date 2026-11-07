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


def decrypt(source: Path, target: Path, key: bytes):
    if source.stat().st_size < 33:
        raise ValueError("Truncated archive")
    with source.open("rb") as src, target.open("xb") as dst:
        os.chmod(target, 0o600)
        if src.read(5) != MAGIC:
            raise ValueError("Invalid backup header")
        iv = src.read(12)
        src.seek(-16, 2)
        tag = src.read(16)
        remaining = source.stat().st_size - 33
        dec = Cipher(algorithms.AES(key), modes.GCM(iv, tag)).decryptor()
        src.seek(17)
        while remaining:
            block = src.read(min(1024 * 1024, remaining))
            if not block:
                raise ValueError("Truncated archive")
            dst.write(dec.update(block))
            remaining -= len(block)
        dst.write(dec.finalize())  # Authenticates before any extraction/restore.


def pg_environment(dsn):
    params = conninfo_to_dict(dsn)
    env = os.environ.copy()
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
        for name, dsn in databases.items():
            command = ["pg_dump", "--format=custom", "--no-owner", "--no-acl"]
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
                    "--no-owner",
                    "--no-acl",
                ]
            with (root / f"{name}.dump").open("wb") as stream:
                subprocess.run(
                    command,
                    env=pg_environment(dsn),
                    stdout=stream,
                    stderr=subprocess.PIPE,
                    check=True,
                    timeout=600,
                )
        for name, path in files.items():
            if not path.exists() or path.is_symlink():
                raise ValueError(f"Missing/unsafe required backup path: {name}")
            if path.is_dir():
                if any(p.is_symlink() for p in path.rglob("*")):
                    raise ValueError("Backup paths must not contain symbolic links")
                shutil.copytree(path, root / name)
            else:
                shutil.copy2(path, root / name)
        manifest = {str(p.relative_to(root)): file_digest(p) for p in root.rglob("*") if p.is_file()}
        (root / "manifest.json").write_text(json.dumps({"version": 1, "files": manifest}, indent=2))
        archive = root / "snapshot.tar"
        members = list(root.iterdir())
        with tarfile.open(archive, "w") as tar:
            for member in members:
                tar.add(member, arcname=member.name)
        target = output / ("pdkp-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ") + ".enc")
        encrypt(archive, target, key_bytes(key_path))
    return target


def unpack(archive: Path, key_path: Path, destination: Path):
    if destination.exists():
        raise ValueError("Restore destination must not exist")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        tar_path = Path(temp) / "snapshot.tar"
        decrypt(archive, tar_path, key_bytes(key_path))
        stage = Path(temp) / "verified"
        stage.mkdir()
        with tarfile.open(tar_path) as tar:
            for member in tar.getmembers():
                if member.issym() or member.islnk() or not (member.isfile() or member.isdir()):
                    raise ValueError("Unsafe archive member")
                if not (stage / member.name).resolve().is_relative_to(stage.resolve()):
                    raise ValueError("Archive traversal rejected")
            tar.extractall(stage, filter="data")
        manifest = json.loads((stage / "manifest.json").read_text())
        actual = {
            str(p.relative_to(stage)): file_digest(p)
            for p in stage.rglob("*")
            if p.is_file() and p.name != "manifest.json"
        }
        if manifest["version"] != 1 or actual != manifest["files"]:
            raise ValueError("Backup integrity mismatch")
        shutil.move(stage, destination)
    return destination


def copy_offsite(archive: Path, destination: Path):
    """Require a different filesystem, then verify an atomic encrypted copy."""
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    if destination.stat().st_dev == archive.stat().st_dev:
        raise ValueError("Offsite copy requires a separate mounted filesystem")
    target = destination / archive.name
    if target.exists():
        raise ValueError("Offsite target already exists")
    temporary = destination / ("." + archive.name + ".partial")
    shutil.copy2(archive, temporary)
    if file_digest(archive) != file_digest(temporary):
        temporary.unlink()
        raise ValueError("Offsite copy failed checksum verification")
    temporary.rename(target)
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
    with psycopg.connect(admin_dsn, autocommit=True) as conn:
        existing = {
            r[0]
            for r in conn.execute(
                "SELECT datname FROM pg_database WHERE datname=ANY(%s)", (list(names.values()),)
            )
        }
        if existing:
            raise ValueError("Restore requires entirely NEW database names")
        for name in names.values():
            conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0").format(sql.Identifier(name)))
            conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(sql.Identifier(name)))
    for path, name in names.items():
        params = conninfo_to_dict(admin_dsn)
        params["dbname"] = name
        env = pg_environment(psycopg.conninfo.make_conninfo(**params))
        subprocess.run(
            ["pg_restore", "--exit-on-error", "--no-owner", "--no-acl", "-d", name, str(path)],
            env=env,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=600,
        )
    return list(names.values())
