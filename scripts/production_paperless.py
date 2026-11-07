"""Cold-copy the authorized archive to the new production database and volumes.

Existing project PostgreSQL and personal PostgreSQL remain running. No DROP,
--clean, volume deletion, source-file writes, account reset or network mutation.
The previous archive/volumes remain available for rollback. Run only after the
bounded database plan is approved and production_databases has completed.
"""

import argparse
import hashlib
import json
import os
import subprocess
import time

import httpx
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo

from knowledge.backup import pg_environment
from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore import admin_dsn
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY
from scripts.production_databases import STATE as DATABASE_STATE

STATE = DIRECTORY / "paperless-cutover.private.json"
PROJECT = "pdkp-production"
SOURCE = "pdkp-lab-paperless-1"
SERVICES = ["pdkp-lab-api", "pdkp-lab-mcp", "pdkp-lab-sync", SOURCE]


def fingerprint(dsn):
    values = {}
    with psycopg.connect(dsn, connect_timeout=10) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for schema, table in conn.execute("SELECT schemaname,tablename FROM pg_tables WHERE schemaname NOT LIKE 'pg_%' AND schemaname<>'information_schema' ORDER BY 1,2").fetchall():
            rows = sorted(hashlib.sha256(row[0].encode()).hexdigest() for row in conn.execute(
                sql.SQL("SELECT to_jsonb(t)::text FROM {}.{} t").format(sql.Identifier(schema), sql.Identifier(table))))
            values[schema + "." + table] = {"rows": len(rows), "sha256": hashlib.sha256("".join(rows).encode()).hexdigest()}
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", required=True)
    parser.add_argument("--resume-verified-copy", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    database = json.loads(DATABASE_STATE.read_text())
    assert database["status"] == "DATABASES_MIGRATED"
    if STATE.exists():
        state = json.loads(STATE.read_text())
        if state.get("status") == "PASS":
            print(json.dumps({"status": "ALREADY_APPLIED", "archive_replaced": False}))
            return
        assert args.resume_verified_copy and state["status"] == "FAILED_SOURCE_RESTORED"
        assert state["new_database_restored"] is True
    else:
        assert not args.resume_verified_copy

    def command(arguments, *, environment=None, stream=None, timeout=120):
        result = subprocess.run(arguments, env=environment, stdout=stream or subprocess.PIPE,
                                stderr=subprocess.PIPE, timeout=timeout)
        if result.returncode:
            save(DIRECTORY / "paperless-cutover-error.private.json", {
                "tool": arguments[0], "stderr": result.stderr.decode(errors="replace"),
                "stdout": result.stdout.decode(errors="replace") if result.stdout else "",
            })
            raise RuntimeError("Cutover operation failed; diagnostics are private")
        return result.stdout

    def docker(*arguments, **kwargs):
        return command(["docker", *arguments], **kwargs)

    info = json.loads(docker("inspect", SOURCE))[0]
    assert info["State"]["Running"]
    image = json.loads(docker("image", "inspect", "pdkp-paperless-pt:e2e"))[0]["Id"]
    langs = docker("run", "--rm", "--network", "none", "--entrypoint", "tesseract", image, "--list-langs").decode()
    assert "por" in langs.splitlines(), "Use an image with Portuguese OCR baked in"
    pg = json.loads(docker("inspect", "pmglo-postgresql"))[0]
    network = "ai-local-postgres-external"
    assert "postgres.localhost" in pg["NetworkSettings"]["Networks"][network]["Aliases"]
    source_dsn = admin_dsn("paperless")
    assert psycopg.conninfo.conninfo_to_dict(source_dsn)["port"] == "55439"
    tls = DIRECTORY / "tls/paperless_app"
    target_dsn = make_conninfo(host="postgres.localhost", hostaddr="127.0.0.1", port="5432",
        dbname="paperless", user="paperless_app", password=database["passwords"]["paperless_app"],
        sslmode="verify-full", sslrootcert=str(tls / "ca.crt"), sslcert=str(tls / "tls.crt"), sslkey=str(tls / "tls.key"))
    if args.resume_verified_copy:
        saved_before = json.loads((DIRECTORY / "paperless-before.private.json").read_text())
        assert fingerprint(target_dsn) == saved_before, "Preserve an unexpectedly changed candidate"
    else:
        assert fingerprint(target_dsn) == {}, "Target Paperless must still be empty"
    target = ROOT / "local/paperless"
    assert target.exists() if args.resume_verified_copy else not target.exists(), "Never overwrite existing archive directories"
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    headers = {"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"], "Accept": "application/json; version=10"}
    with httpx.Client(base_url="http://127.0.0.1:18080", headers=headers, trust_env=False, timeout=30) as client:
        response = client.get("/api/documents/", params={"page_size": 1})
        response.raise_for_status()
        count = response.json()["count"]
        pending_records = 0
        page = "/api/tasks/?page_size=100"
        while page:
            response = client.get(page)
            response.raise_for_status()
            data = response.json()
            pending_records += sum(t.get("status") in {"pending", "started"} for t in data["results"])
            page = data.get("next")
            if page:
                assert page.startswith("http://127.0.0.1:18080/api/tasks/")
    # Task-history status alone can survive a previous worker interruption.
    # Preserve those records; prove there is no active/reserved/unacked or queued
    # work on the actual source broker before taking the cold copy.
    probe = """
import os,json
os.environ.setdefault('DJANGO_SETTINGS_MODULE','paperless.settings')
import django; django.setup()
from paperless.celery import app
from django.conf import settings
import redis
i=app.control.inspect(timeout=3)
counts={}
for name in ['active','reserved','scheduled']:
    workers=getattr(i,name)()
    assert workers, 'Source worker must answer the drain probe'
    counts[name]=sum(len(v) for v in workers.values())
r=redis.Redis.from_url(settings.CELERY_BROKER_URL)
counts['queued']=sum(r.llen(k) for k in r.scan_iter() if r.type(k)==b'list')
counts['unacked']=r.hlen('unacked')
print(json.dumps(counts))
"""
    drain = json.loads(docker("exec", SOURCE, "python", "-c", probe))
    assert not any(drain.values()), "Drain actual workers and broker queues first"
    secret = json.loads(docker("exec", SOURCE, "python", "-c",
        "import os,json; os.environ.setdefault('DJANGO_SETTINGS_MODULE','paperless.settings'); import django; django.setup(); from django.conf import settings; print(json.dumps({'key':settings.SECRET_KEY}))"))["key"]
    secrets_dir = ROOT / "local/secrets"
    secrets_dir.mkdir(mode=0o700, exist_ok=True)
    for name, value in [("paperless_db_password", database["passwords"]["paperless_app"]), ("paperless_secret_key", secret)]:
        path = secrets_dir / name
        if args.resume_verified_copy:
            assert path.read_text() == value, "Preserve an unexpected existing secret"
        else:
            assert not path.exists(), "Preserve an existing secret; review before reuse"
            path.write_text(value)
            path.chmod(0o600)
    env = DIRECTORY / "paperless.compose.private.env"
    env.write_text("PAPERLESS_IMAGE=" + image + "\nPAPERLESS_DBHOST=postgres.localhost\nPAPERLESS_DBPORT=5432\nPAPERLESS_DATABASE_NETWORK=" + network + "\nPAPERLESS_URL=http://localhost:18080\n")
    env.chmod(0o600)
    compose = ["compose", "--env-file", str(ROOT / "config/office-images.example.env"), "--env-file", str(env),
               "-p", PROJECT, "-f", str(ROOT / "deploy/compose.yaml"), "-f", str(ROOT / "deploy/compose.office.yaml")]
    docker(*compose, "config", "--quiet")
    active = docker("ps", "--format", "{{.Names}}").decode().splitlines()
    running = [name for name in SERVICES if name in active]
    state = {"status": "PREPARED", "originally_running": running, "source": SOURCE,
             "target_project": PROJECT, "paperless_dsn": target_dsn, "document_count": count,
             "source_task_history_pending_records": pending_records, "source_drain_counts": drain,
             "rollback_required": True, "new_database_restored": False}
    save(STATE, state)
    try:
        first = [name for name in running if name != SOURCE]
        if first:
            docker("stop", "--time", "30", *first)
        docker("stop", "--time", "60", SOURCE)
        state["writers_stopped"] = True
        save(STATE, state)
        before = fingerprint(source_dsn)
        if args.resume_verified_copy:
            changed = {name for name in before if before[name] != saved_before.get(name)}
            assert changed <= {"public.documents_paperlesstask"}, "Source documents or identities changed; preserve both copies for a fresh plan"
            files = json.loads((DIRECTORY / "paperless-files-before.private.json").read_text())
            assert all(hashlib.sha256((target / name).read_bytes()).hexdigest() == digest
                       for name, digest in files.items() if name.startswith("media/"))
            if changed:
                # Native database migration of task history only, never document
                # interpretation or a second ingestion engine. No DELETE/DROP.
                with psycopg.connect(source_dsn) as src, psycopg.connect(target_dsn) as dst:
                    src.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    cols = [row[0] for row in src.execute("SELECT attname FROM pg_attribute WHERE attrelid='public.documents_paperlesstask'::regclass AND attnum>0 AND NOT attisdropped ORDER BY attnum")]
                    dst.execute("CREATE TEMP TABLE pdkp_cutover_tasks (LIKE public.documents_paperlesstask INCLUDING DEFAULTS) ON COMMIT DROP")
                    with src.cursor().copy("COPY public.documents_paperlesstask TO STDOUT (FORMAT BINARY)") as reader:
                        with dst.cursor().copy("COPY pdkp_cutover_tasks FROM STDIN (FORMAT BINARY)") as writer:
                            for block in reader:
                                writer.write(block)
                    assignments = sql.SQL(",").join(sql.SQL("{}=excluded.{}").format(sql.Identifier(c),sql.Identifier(c)) for c in cols if c != "id")
                    dst.execute(sql.SQL("INSERT INTO public.documents_paperlesstask SELECT * FROM pdkp_cutover_tasks ON CONFLICT(id) DO UPDATE SET {}").format(assignments))
                    dst.execute("LOCK TABLE public.documents_paperlesstask IN ACCESS EXCLUSIVE MODE")
                    sequence = dst.execute("SELECT pg_get_serial_sequence('public.documents_paperlesstask','id')").fetchone()[0]
                    last = dst.execute(sql.SQL("SELECT last_value FROM {}").format(sql.Identifier(*sequence.split('.')))).fetchone()[0]
                    highest = dst.execute("SELECT coalesce(max(id),1) FROM public.documents_paperlesstask").fetchone()[0]
                    if highest > last:
                        dst.execute("SELECT setval(%s::regclass,%s,true)", (sequence, highest))
            save(DIRECTORY / "paperless-resume-before.private.json", before)
            state["resume_only_task_history_reconciled"] = True
        else:
            save(DIRECTORY / "paperless-before.private.json", before)
            target.mkdir(mode=0o700)
            for name in ["media", "data", "consume", "export"]:
                (target / name).mkdir(mode=0o700)
                docker("cp", SOURCE + ":/usr/src/paperless/" + name + "/.", str(target / name))
            files = {str(p.relative_to(target)): hashlib.sha256(p.read_bytes()).hexdigest()
                     for p in target.rglob("*") if p.is_file()}
            save(DIRECTORY / "paperless-files-before.private.json", files)
            dump = DIRECTORY / "paperless-cutover.dump"
            with dump.open("xb") as stream:
                command(["pg_dump", "--format=custom", "--no-owner", "--no-acl"],
                        environment=pg_environment(source_dsn), stream=stream)
            dump.chmod(0o600)
            command(["pg_restore", "--exit-on-error", "--single-transaction", "--no-owner", "--no-acl", "-d", "paperless", str(dump)],
                    environment=pg_environment(target_dsn))
        assert fingerprint(target_dsn) == before, "All restored table values must match before startup"
        state["new_database_restored"] = True
        state["all_table_hashes_match_before_startup"] = True
        save(STATE, state)
        docker(*compose, "up", "-d", timeout=120)
        deadline = time.monotonic() + 180
        with httpx.Client(base_url="http://127.0.0.1:18080", headers=headers, trust_env=False,
                          follow_redirects=False, timeout=20) as client:
            while True:
                try:
                    response = client.get("/api/documents/", params={"page_size": 1})
                    if response.status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                if time.monotonic() > deadline:
                    raise RuntimeError("New Paperless failed authenticated readiness")
                time.sleep(2)
            assert response.json()["count"] == count
            baseline = json.loads((ROOT / "local/e2e_real/restore_drill_v4/state.private.json").read_text())
            for item in baseline["original_hashes"].values():
                response = client.get(f"/api/documents/{item['id']}/download/", params={"original": "true"})
                response.raise_for_status()
                assert hashlib.sha256(response.content).hexdigest() == item["sha256"]
                response = client.get(f"/api/documents/{item['id']}/")
                response.raise_for_status()
                assert len(response.json()["content"]) > 1000
        after = fingerprint(target_dsn)
        # Token authentication must not change users' chosen password hashes.
        for name in ["public.auth_user", "public.authtoken_token"]:
            assert before[name] == after[name]
        state.update(status="PASS", rollback_required=False, original_password_hashes_preserved=True,
                     original_api_tokens_preserved=True, private_original_hashes_match=True,
                     ocr_text_available=True, original_archive_preserved_stopped=True,
                     legacy_sync_stopped=True, tls_verify_full=True)
        # Retain the existing read portals pending their own final PIF deployment.
        for name in running:
            if name not in {SOURCE, "pdkp-lab-sync"}:
                docker("start", name)
        save(STATE, state)
        database.update(paperless_data_restored=True, paperless_cutover="PASS")
        save(DATABASE_STATE, database)
        print(json.dumps({k:state[k] for k in ["status", "document_count", "all_table_hashes_match_before_startup",
            "original_password_hashes_preserved", "original_api_tokens_preserved", "private_original_hashes_match",
            "ocr_text_available", "tls_verify_full", "legacy_sync_stopped"]}))
    except BaseException:
        # Stop only this new project; never remove its volumes or databases.
        subprocess.run(["docker", *compose, "stop"], capture_output=True, timeout=120)
        for name in [SOURCE, *[n for n in running if n != SOURCE]]:
            docker("start", name)
        state.update(status="FAILED_SOURCE_RESTORED", rollback_required=False)
        save(STATE, state)
        raise


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "paperless-cutover-failure.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
