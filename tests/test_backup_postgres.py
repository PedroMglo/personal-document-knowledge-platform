"""Real pg_dump/pg_restore with synthetic files; full Paperless restore is a separate E2E test."""

import os
from uuid import uuid4

import psycopg
import pytest
from psycopg import sql

from knowledge.backup import restore_new_databases, snapshot, unpack
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import configure

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.environ.get("PDKP_LAB_DB") != "yes", reason="Requires disposable PostgreSQL"),
]


def test_real_encrypted_database_and_file_restore(tmp_path):
    configure()
    source = tmp_path / "synthetic_media"
    source.mkdir()
    (source / "original.txt").write_text("Synthetic original for restoration proof, not a Paperless import.")
    key = tmp_path / "key"
    key.write_text(os.urandom(32).hex())
    key.chmod(0o600)
    archive = snapshot(
        tmp_path / "backups",
        key,
        {"home_knowledge": os.environ["HOME_MIGRATION_URL"]},
        {"media": source},
        quiesced=True,
    )
    verified = unpack(archive, key, tmp_path / "verified")
    assert (verified / "media/original.txt").read_bytes() == (source / "original.txt").read_bytes()
    prefix = "restore_" + uuid4().hex[:8] + "_"
    names = []
    try:
        names = restore_new_databases(verified, LAB_ADMIN, prefix)
        with psycopg.connect(LAB_ADMIN.replace("knowledge_control", names[0])) as conn:
            assert conn.execute("SELECT count(*) FROM core.rooms").fetchone()[0] >= 2
            assert conn.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
        with pytest.raises(ValueError):
            restore_new_databases(verified, LAB_ADMIN, prefix)
    finally:
        with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
            for name in names:
                conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))
