"""Exercise the application recovery point with two disposable PostgreSQL clusters."""

import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from knowledge import airflow_recovery
from knowledge.airflow_recovery import (
    AIRFLOW_STATE_MEMBERS,
    BROKER,
    MEMBERS,
    RECEIPT,
    capture,
    copy_to_mount,
    restore,
)
from knowledge.backup import file_digest, pg_environment, restore_database_set
from scripts import airflow_recovery as recovery_cli

pytestmark = [pytest.mark.integration,
              pytest.mark.skipif(os.environ.get("PDKP_RECOVERY_FIXTURE") != "yes", reason="Two disposable clusters required")]

ROOT = Path(__file__).resolve().parents[1]
RELEASE = "a" * 40
INVENTORY = """
import json, sys
from unittest.mock import patch
from test_paperless_inventory_postgres import PaperlessFixture, PaperlessReader, load_paperless_inventory
domain, state_dir, database = sys.argv[1:]
credentials = json.load(sys.stdin)
restricted = domain == 'personal'
policy = {'domain_id': domain, 'database': database, 'route_revision': 1,
          'processing_profile': 'paperless-archive-pages-ai-v1', 'allow_restricted': restricted,
          'sensitivity': 'restricted' if restricted else 'technical', 'route': {
              'require_all_tags': ['Sensivel/Restrito'] if restricted else ['Casa'],
              'deny_any_tags': ['Rever/Indexacao'], 'approved_owner_ids': [7],
              'approval_tag': 'Pessoal/Aprovado' if restricted else 'Indexacao/Aprovada'}}
with patch.object(PaperlessReader, 'get', autospec=True, side_effect=PaperlessFixture().get):
    result = load_paperless_inventory(policy=policy, state_dir=state_dir, credentials=credentials,
                                    paperless={'base':'http://paperless.example.invalid','token':'synthetic'})
    assert result.loads_ids
"""
DRIVE = """
import json, sys
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import psycopg2
from pipelines.drive_inventory import load_drive_inventory
from sources.pdkp_drive import FOLDER
from test_drive_publication_postgres import DriveFixture, Ledger, PaperlessArchive, PaperlessFixture, POLICY, publish_batch

mode, state_dir, receipt_state = sys.argv[1:]
credentials = json.load(sys.stdin)
folder = 'fixture-folder'

def get(path, params):
    if path == f'files/{folder}':
        return {'id':folder, 'mimeType':FOLDER, 'trashed':False}
    return {'files':[{'id':'drive-fixture','parents':[folder],'trashed':False,'version':'1',
                      'mimeType':'application/pdf','capabilities':{'canDownload':True}}]}

with patch('pipelines.drive_inventory.DriveAPI') as drive_api:
    drive_api.return_value.get = get
    result = load_drive_inventory(folder_id=folder, oauth={}, credentials=credentials, state_dir=state_dir)
    assert bool(result.loads_ids) == (mode == 'capture')

paperless = PaperlessFixture()
if mode == 'resume':
    saved = json.loads(Path(receipt_state).read_text())
    paperless.tasks = saved['tasks']
    paperless.documents = {int(key): value for key, value in saved['documents'].items()}
    paperless.roots = {int(key): value for key, value in saved['roots'].items()}
    paperless.lose_patch_after_effect = False
with (closing(psycopg2.connect(host=credentials['query']['host'], port=credentials['port'],
                              dbname=credentials['database'], user=credentials['username'])) as session,
      closing(PaperlessArchive('https://paperless.example.invalid','fixture', POLICY)) as archive,
      patch.object(archive, '_request', side_effect=paperless.request)):
    ledger = Ledger(session)
    def publish():
        return publish_batch(ledger, archive, DriveFixture(), folder, state_dir, 1024)

    if mode == 'capture':
        assert publish() == {'needs_review':1}
        assert len(ledger.inflight()) == 1 and ledger.inflight()[0].task_uuid is None
        assert len(paperless.tasks) == 1
        Path(receipt_state).write_text(json.dumps({key:getattr(paperless,key) for key in ('tasks','documents','roots')}))
    else:
        assert publish() == {'archived':1}
        assert publish() == {} and not ledger.inflight()
        assert len(paperless.tasks) == 1 and not any(method == 'POST' for method, _ in paperless.writes)
        assert ledger.latest_completed('drive-fixture').root_id == 42
"""


def db_at(admin, name):
    return make_conninfo(**{**conninfo_to_dict(admin), "dbname": name})


def command(dsn, statement):
    with psycopg.connect(dsn) as connection:
        cursor = connection.execute(statement)
        return cursor.fetchall() if cursor.description else None


def run_dlt(admin, name, state, program, *arguments):
    state.mkdir(exist_ok=True)
    params = conninfo_to_dict(db_at(admin, name))
    environment = {**os.environ, "DLT_USE_JSON": "simplejson", "DLT_PROJECT_DIR": str(ROOT / "airflow/dlt"),
                   "PYTHONPATH": os.pathsep.join(str(ROOT / directory) for directory in (
                       "airflow/dlt", "airflow/scripts", "airflow/tests/integration"))}
    # libpq takes the Unix socket directory from the URL query. Keeping it in
    # the authority would make the driver parse the socket path as the database.
    assert params["host"].startswith("/")
    credentials = {"host": "localhost", "port": int(params["port"]), "database": name, "username": params["user"],
                   "password": params.get("password", ""), "query": {"host": params["host"]}}
    result = subprocess.run([os.environ["PDKP_RECOVERY_DLT_PYTHON"], "-B", "-c", program, *arguments],
                            text=True, input=json.dumps(credentials), env=environment, capture_output=True, timeout=90)
    if result.returncode:
        pytest.fail("Disposable dlt inventory failed:\n" + result.stderr[-2500:])


def test_fenced_capture_restore_and_dlt_resume(tmp_path, monkeypatch, capsys):
    source = os.environ["PDKP_RECOVERY_SOURCE_DSN"]
    target = os.environ["PDKP_RECOVERY_TARGET_DSN"]
    identity_sql = "SELECT system_identifier::text FROM pg_catalog.pg_control_system()"
    source_cluster, = command(source, identity_sql)[0]
    target_cluster, = command(target, identity_sql)[0]
    assert source_cluster != target_cluster
    slots = {name: f"pdkp_dr_{name}" for name in ("control", "paperless", "home", "personal")}
    slots.update(drive_raw="pdkp_dr_drive", drive_archive="pdkp_dr_drive")
    names = {name: db_at(source, name) for name in slots.values()}
    with psycopg.connect(source, autocommit=True) as admin:
        for name in names:
            admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    for cluster in (source, target):
        command(cluster, "CREATE ROLE pdkp_dr_reader NOLOGIN")
    command(source, "CREATE ROLE pdkp_dr_capture LOGIN BYPASSRLS")
    command(target, "CREATE ROLE pdkp_dr_capture NOLOGIN")
    command(source, """
        REVOKE ALL ON DATABASE pdkp_dr_home, pdkp_dr_personal FROM PUBLIC;
        GRANT CONNECT ON DATABASE pdkp_dr_home TO pdkp_dr_reader;
    """)
    command(names[slots["control"]], """
        CREATE TABLE domains(id text PRIMARY KEY);
        CREATE TABLE document_routes(id int);
        CREATE TABLE webhook_hints(paperless_id bigint, processed_at timestamptz);
        INSERT INTO webhook_hints VALUES (11,NULL)
    """)
    command(names[slots["paperless"]], "CREATE TABLE documents_document(id int); INSERT INTO documents_document VALUES (1)")
    command(names[slots["drive_raw"]], (ROOT / "airflow/scripts/sql/001_drive_publications.sql").read_text())
    paths = {name: tmp_path / name for name in MEMBERS}
    for path in paths.values():
        path.mkdir()
    aof = paths[BROKER] / "appendonlydir"
    aof.mkdir()
    (aof / "appendonly.aof.manifest").write_text("file appendonly.aof.1.incr.aof seq 1 type i\n")
    (aof / "appendonly.aof.1.incr.aof").touch()
    for domain in ("home", "personal"):
        database = slots[domain]
        command(names[database], """
            CREATE SCHEMA documents; CREATE TABLE documents.sources(id int);
            CREATE SCHEMA ingestion; CREATE TABLE ingestion.index_publications(batch_id uuid);
        """)
        state = paths[f"airflow_{domain}_reconcile_state"] / "inventory"
        run_dlt(source, database, state, INVENTORY, domain, str(state), database)
    command(names[slots["home"]], """
        GRANT USAGE ON SCHEMA documents TO pdkp_dr_reader;
        GRANT SELECT ON documents.sources TO pdkp_dr_reader;
        ALTER TABLE documents.sources ENABLE ROW LEVEL SECURITY;
        CREATE POLICY read_fixture ON documents.sources FOR SELECT TO pdkp_dr_reader USING (id > 0);
        INSERT INTO documents.sources VALUES (-1), (1);
    """)
    for domain in ("home", "personal"):
        (paths[f"airflow_{domain}_index_state"] / "pending.json").write_text(json.dumps({"domain": domain}))
    (paths["paperless_media"] / "original.pdf").write_bytes(b"synthetic original")
    (paths["paperless_data"] / "manifest.json").write_text('{"nested":true}')
    configuration = paths["configuration"]
    (configuration / "domains.yaml").write_text("domains: []\n")
    (configuration / "paperless.compose.private.env").write_text("PAPERLESS_OCR_LANGUAGE=por+eng\n")
    (configuration / "airflow-deployment.json").write_text(json.dumps({"project_id": "pdkp", "commit_sha": RELEASE}))
    drive_state = paths["airflow_drive_state"] / "inventory"
    paperless_state = paths["paperless_data"] / "fixture-archive-state.json"
    run_dlt(source, slots["drive_raw"], drive_state, DRIVE, "capture", str(drive_state), str(paperless_state))
    key = tmp_path / "key"
    key.write_text(os.urandom(32).hex())
    key.chmod(0o600)
    output = tmp_path / "encrypted"
    grant_profile = ROOT / "airflow/scripts/sql/005_backup_capture_grants.sql"
    for dbname, dsn in names.items():
        owner = conninfo_to_dict(dsn)["user"]
        grant = [
            "psql", "-X", "-v", f"backup_database={dbname}", "-v", "backup_role=pdkp_dr_capture",
            "-v", f"object_owners={json.dumps([owner])}", "-f", str(grant_profile),
        ]
        subprocess.run(grant, env=pg_environment(dsn, isolated=True), capture_output=True, check=True, timeout=30)
    dsns = {slot: make_conninfo(**{**conninfo_to_dict(names[name]), "user": "pdkp_dr_capture"})
            for slot, name in slots.items()}
    paperless_source = names[slots["paperless"]]
    command(paperless_source, "CREATE TABLE after_provisioning(id int); INSERT INTO after_provisioning VALUES (8)")
    large_object, = command(paperless_source, "SELECT lo_from_bytea(0, 'synthetic blob'::bytea)")[0]
    for statement in (
        "INSERT INTO documents_document VALUES (3)",
        "UPDATE documents_document SET id = 3",
        "DELETE FROM documents_document",
        "TRUNCATE TABLE documents_document",
        "CREATE TABLE capture_writes(id int)",
        f"SELECT lo_unlink({large_object})",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            command(dsns["paperless"], statement)
    segment = aof / "appendonly.aof.1.incr.aof"
    segment.unlink()
    with pytest.raises(ValueError, match="missing or conflicting active segments"):
        capture(output, key, dsns, paths, release=RELEASE, quiesced=True)
    segment.touch()
    with psycopg.connect(names[slots["paperless"]]) as pending:
        pending.execute("INSERT INTO documents_document VALUES (2)")
        with pytest.raises(psycopg.errors.LockNotAvailable):
            capture(output, key, dsns, paths, release=RELEASE, quiesced=True)
        pending.rollback()
    assert not list(output.iterdir())
    snapshot = airflow_recovery.snapshot
    original = paths["paperless_media"] / "original.pdf"

    def changed_media(*arguments, **options):
        result = snapshot(*arguments, **options)
        original.write_bytes(b"synthetic changed during capture")
        return result

    with monkeypatch.context() as scoped:
        scoped.setattr(airflow_recovery, "snapshot", changed_media)
        with pytest.raises(ValueError, match="changed during capture"):
            capture(output, key, dsns, paths, release=RELEASE, quiesced=True)
    assert not list(output.iterdir())
    original.write_bytes(b"synthetic original")
    held = {"project_id": "pdkp", "environment": "dev", "release": RELEASE,
            "operation_id": "b" * 32, "window_id": "c" * 32}
    checks = iter((held, held | {"window_id": "d" * 32}))
    with pytest.raises(ValueError, match="maintenance changed"):
        capture(output, key, dsns, paths, release=RELEASE, quiesced=True, verify_maintenance=checks.__next__)
    assert not list(output.iterdir())
    archive = capture(output, key, dsns, paths, release=RELEASE, quiesced=True, verify_maintenance=lambda: held)
    assert archive.stat().st_mode & 0o777 == 0o600

    # The disposable copy uses a separate mounted tmpfs. The fixture supplies
    # its test identity because tmpfs does not have a production filesystem UUID.
    mount = Path("/dev/shm")
    run = subprocess.run

    def find_fixture_mount(arguments, **kwargs):
        if arguments[0] == "findmnt":
            assert arguments[-1] == str(mount)
            return subprocess.CompletedProcess(arguments, 0, stdout="synthetic-test-filesystem\n")
        return run(arguments, **kwargs)

    monkeypatch.setattr(subprocess, "run", find_fixture_mount)
    with TemporaryDirectory(prefix="pdkp-independent-", dir=mount) as independent:
        directory = Path(independent)
        project = directory.name + "/backups"
        with pytest.raises(ValueError, match="filesystem is unavailable"):
            copy_to_mount(archive, mount, filesystem_uuid="wrong", project_directory=project)
        with pytest.raises(ValueError, match="capture receipt"):
            copy_to_mount(archive, mount, filesystem_uuid="synthetic-test-filesystem",
                          project_directory=project, expected_sha256="0" * 64)
        assert not list(directory.iterdir())
        with pytest.raises(ValueError, match="approved mountpoint"):
            copy_to_mount(archive, mount, filesystem_uuid="synthetic-test-filesystem",
                          project_directory=directory.name + "/../backups")
        (directory / "redirect").symlink_to(tmp_path, target_is_directory=True)
        with pytest.raises(NotADirectoryError):
            copy_to_mount(archive, mount, filesystem_uuid="synthetic-test-filesystem",
                          project_directory=directory.name + "/redirect/backups")
        assert not (tmp_path / "backups").exists()
        digest = file_digest(archive)
        journal = tmp_path / "capture.json"
        capture_record = {"archive": {"name": archive.name, "sha256": digest},
                          "released": True, "environment": "dev", "release": RELEASE}
        journal.write_text(json.dumps(capture_record))
        with monkeypatch.context() as scoped:
            scoped.setattr(sys, "argv", ["recovery", "copy-cycle", str(journal), str(output), str(mount),
                                         "--filesystem-uuid", "synthetic-test-filesystem", "--project-directory", project])
            recovery_cli.main()
        copy_receipt = json.loads(capsys.readouterr().out)
        assert copy_receipt == {"status": "COPY_VERIFIED", "archive": archive.name, "sha256": digest,
                                "filesystem_uuid": "synthetic-test-filesystem"}
        assert json.loads(journal.read_text()) == capture_record | {"independent_copy": copy_receipt}
        copy = directory / "backups" / archive.name
        assert copy.parent == directory / "backups"
        assert copy_to_mount(archive, mount, filesystem_uuid="synthetic-test-filesystem",
                             project_directory=project) == copy
        assert copy.stat().st_dev != archive.stat().st_dev
        assert file_digest(copy) == file_digest(archive)
        restored_files = tmp_path / "restored"
        with pytest.raises(ValueError, match="separate target cluster"):
            restore(copy, key, tmp_path / "same-cluster", source, target_cluster=source_cluster, release=RELEASE)
        with pytest.raises(ValueError, match="different Airflow environment"):
            restore(copy, key, tmp_path / "wrong-environment", target, target_cluster=target_cluster, release=RELEASE,
                    expected_sha256=digest, environment="prd")
        assert not (tmp_path / "wrong-environment").exists()
        assert command(target, "SELECT datname FROM pg_database WHERE datname LIKE 'pdkp_dr_%'") == []
        assert set(restore(copy, key, restored_files, target, target_cluster=target_cluster, release=RELEASE,
                           expected_sha256=digest, environment="dev")) == set(names)

    assert (restored_files / "paperless_media/original.pdf").read_bytes() == b"synthetic original"
    assert restored_files.stat().st_mode & 0o777 == 0o700
    assert json.loads((restored_files / RECEIPT).read_text())["airflow_maintenance"] == held
    assert (restored_files / "paperless_data/manifest.json").read_text() == '{"nested":true}'
    assert AIRFLOW_STATE_MEMBERS <= {path.name for path in restored_files.iterdir()}
    for domain in ("home", "personal"):
        pending_file = restored_files / f"airflow_{domain}_index_state/pending.json"
        assert json.loads(pending_file.read_text()) == {"domain": domain}
    assert command(db_at(target, slots["control"]), "SELECT paperless_id,processed_at FROM webhook_hints") == [
        (11, None),
    ]
    assert command(db_at(target, slots["paperless"]), "SELECT id FROM documents_document") == [(1,)]
    assert command(db_at(target, slots["paperless"]), "SELECT id FROM after_provisioning") == [(8,)]
    assert command(db_at(target, slots["paperless"]), f"SELECT lo_get({large_object})") == [(b"synthetic blob",)]
    assert command(db_at(target, slots["home"]), "SELECT id FROM documents.sources ORDER BY id") == [(-1,), (1,)]
    with psycopg.connect(db_at(target, slots["home"])) as reader:
        reader.execute("SET ROLE pdkp_dr_reader")
        assert reader.execute("SELECT id FROM documents.sources").fetchall() == [(1,)]
    with pytest.raises(ValueError, match="archived database name"):
        restore_database_set({restored_files / f"{slots['paperless']}.dump": "unexpected_destination"}, target,
                             target_cluster=target_cluster, preserve_privileges=True)
    assert command(target, "SELECT 1 FROM pg_database WHERE datname='unexpected_destination'") == []
    assert command(target, """
        SELECT has_database_privilege('pdkp_dr_reader', 'pdkp_dr_home', 'CONNECT'),
               has_database_privilege('pdkp_dr_reader', 'pdkp_dr_personal', 'CONNECT')
    """) == [(True, False)]
    drive_state = restored_files / "airflow_drive_state/inventory"
    assert (drive_state / "pdkp_drive_inventory/state.json").is_file()
    run_dlt(target, slots["drive_raw"], drive_state, DRIVE, "resume", str(drive_state),
            str(restored_files / "paperless_data/fixture-archive-state.json"))
    for domain in ("home", "personal"):
        name = slots[domain]
        restored = db_at(target, name)
        assert command(restored, "SELECT has_table_privilege('pdkp_dr_reader','documents.sources','SELECT')") == [
            (domain == "home",)
        ]
        state = restored_files / f"airflow_{domain}_reconcile_state/inventory"
        run_dlt(target, name, state, INVENTORY, domain, str(state), name)
        assert command(restored, "SELECT changes FROM pdkp_raw.paperless_scans ORDER BY observed_at") == [(1,), (0,)]
        assert command(restored, "SELECT count(*) FROM pdkp_raw.paperless_sources") == [(1,)]
