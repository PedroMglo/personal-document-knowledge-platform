"""Boot a private QA Paperless from the verified production backup, never live data.

Uses working copies of restored files, preserving the verified manifest tree.
Only a new role and the already-restored QA database on 55439 are modified.
The older project's clone is briefly paused to reuse its loopback port, then
restarted. Production, personal PostgreSQL and original files remain untouched.
"""

import hashlib
import json
import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql

from scripts.e2e_pif_prepare import save
from scripts.lab_databases import LAB_ADMIN
from scripts.lab_env import ROOT
from scripts.production_databases import DIRECTORY


def main():
    os.umask(0o077)
    directory = Path(json.loads((DIRECTORY / "backup.latest.private.json").read_text())["directory"])
    result_path = directory / "result.private.json"
    result = json.loads(result_path.read_text())
    assert result["status"] == "PASS"
    if result.get("restored_web_service") == "PASS":
        print(json.dumps({"status": "ALREADY_VERIFIED"}))
        return
    work = directory / "web-restore"
    verified = directory / "verified"
    restored = json.loads((directory / "restored-map.private.json").read_text())
    database = restored["paperless"]
    assert database.startswith("restore_prod_")
    if work.exists():
        state = json.loads((work / "state.private.json").read_text())
        assert state["status"] == "PREPARED" and state["database"] == database
        role, password = state["role"], state["password"]
    else:
        work.mkdir(mode=0o700)
        role = "restore_prod_web_" + uuid4().hex[:10]
        password = secrets.token_urlsafe(40)
        state = {"database": database, "role": role, "password": password, "status": "PREPARED"}
        save(work / "state.private.json", state)
    with psycopg.connect(LAB_ADMIN, autocommit=True) as conn:
        if conn.execute("SELECT 1 FROM pg_roles WHERE rolname=%s", (role,)).fetchone():
            assert conn.execute("SELECT pg_get_userbyid(datdba) FROM pg_database WHERE datname=%s", (database,)).fetchone()[0] == role
        else:
            conn.execute(sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(sql.Identifier(role),sql.Literal(password)))
            conn.execute(sql.SQL("ALTER DATABASE {} OWNER TO {}").format(sql.Identifier(database),sql.Identifier(role)))
    from scripts.e2e_private_restore import admin_dsn

    with psycopg.connect(admin_dsn(database)) as conn:
        conn.execute(sql.SQL("ALTER SCHEMA public OWNER TO {}").format(sql.Identifier(role)))
        for name, kind in conn.execute("SELECT relname,relkind FROM pg_class r WHERE relnamespace='public'::regnamespace AND relkind IN ('r','p','S','v','m') AND (relkind<>'S' OR NOT EXISTS (SELECT 1 FROM pg_depend WHERE classid='pg_class'::regclass AND objid=r.oid AND deptype IN ('a','i')))").fetchall():
            command = {"S": "SEQUENCE", "v": "VIEW", "m": "MATERIALIZED VIEW"}.get(kind, "TABLE")
            conn.execute(sql.SQL("ALTER " + command + " public.{} OWNER TO {}").format(sql.Identifier(name),sql.Identifier(role)))
    files = work / "files"
    if not files.exists():
        files.mkdir(mode=0o700)
        for name in ["media", "data", "consume", "export"]:
            shutil.copytree(verified / ("paperless_" + name), files / ("paperless_" + name))
        state["working_files_prepared"] = True
        save(work / "state.private.json", state)
    else:
        assert state.get("working_files_prepared") is True
    key = files / "paperless_data/.restore-key.private"
    key.write_bytes((verified / "configuration/paperless-secrets/paperless_secret_key").read_bytes())
    key.chmod(0o600)
    app_env = work / "paperless.private.env"
    app_env.write_text("PAPERLESS_DBHOST=pdkp-lab-postgres-1\nPAPERLESS_DBPORT=5432\nPAPERLESS_DBNAME=" + database
        + "\nPAPERLESS_DBUSER=" + role + "\nPAPERLESS_DBPASS=" + password
        + "\nPAPERLESS_SECRET_KEY_FILE=/usr/src/paperless/data/.restore-key.private\n")
    app_env.chmod(0o600)
    image_env = dict(line.split("=",1) for line in (DIRECTORY / "paperless.compose.private.env").read_text().splitlines() if "=" in line)
    env = work / "compose.private.env"
    env.write_text("RESTORE_PAPERLESS_IMAGE=" + image_env["PAPERLESS_IMAGE"] + "\nRESTORE_ENV_FILE=" + str(app_env)
        + "\nRESTORE_FILES=" + str(files) + "\nRESTORE_DATABASE_NETWORK=pdkp-lab_default\n")
    env.chmod(0o600)

    def docker(*args):
        r = subprocess.run(["docker", *args], capture_output=True, timeout=120)
        if r.returncode:
            save(work / "docker-error.private.json", {"stdout":r.stdout.decode(errors="replace"),"stderr":r.stderr.decode(errors="replace")})
            raise RuntimeError("Disposable web restore failed; diagnostics are private")
        return r.stdout

    old = "pdkp-restore-v4-paperless-1"
    old_running = json.loads(docker("inspect",old))[0]["State"]["Running"]
    compose = ["compose", "--env-file",str(env),"-p","pdkp-production-restore","-f",str(ROOT / "deploy/compose.restore.yaml")]
    save(work / "maintenance.private.json", {"old_clone_was_running":old_running,"restart_required":old_running})
    try:
        if old_running:
            docker("stop","--time","30",old)
        docker(*compose,"up","-d")
        admin = json.loads((ROOT / "local/paperless.lab.json").read_text())["PAPERLESS_ADMIN_TOKEN"]
        reader = json.loads((verified / "configuration/api.runtime.json").read_text())["PAPERLESS_QUERY_HOME_TOKEN"]
        with httpx.Client(base_url="http://127.0.0.1:18090", trust_env=False, follow_redirects=False,
                          timeout=30,headers={"Authorization":"Token " + admin}) as client:
            deadline=time.monotonic()+180
            while True:
                try:
                    response=client.get("/api/documents/",params={"page_size":1})
                    if response.status_code==200:
                        break
                except httpx.TransportError:
                    pass
                if time.monotonic()>deadline:
                    raise RuntimeError("Restored Paperless did not become ready")
                time.sleep(2)
            # Native API counts are permission-scoped and exclude trash; compare
            # the same identity before/after, not the raw table cardinality.
            expected=json.loads((verified / "configuration/paperless-cutover.private.json").read_text())["document_count"]
            assert response.json()["count"]==expected
            originals=json.loads((ROOT / "local/e2e_real/restore_drill_v4/state.private.json").read_text())["original_hashes"]
            for item in originals.values():
                response=client.get(f"/api/documents/{item['id']}/download/",params={"original":"true"})
                response.raise_for_status()
                assert hashlib.sha256(response.content).hexdigest()==item["sha256"]
                response=client.get(f"/api/documents/{item['id']}/")
                response.raise_for_status()
                assert len(response.json()["content"])>1000
                assert client.get(f"/api/documents/{item['id']}/",headers={"Authorization":"Token " + reader}).status_code in {403,404}
        with psycopg.connect(admin_dsn(database)) as conn:
            all_rows=conn.execute("SELECT count(*) FROM public.documents_document").fetchone()[0]
            active_rows=conn.execute("SELECT count(*) FROM public.documents_document WHERE deleted_at IS NULL").fetchone()[0]
        result.update(restored_web_service="PASS",restored_document_count=expected,
                      restored_all_document_rows=all_rows,restored_active_document_rows=active_rows,
                      restored_originals_verified=len(originals),restored_ocr_available=True,
                      restored_private_reader_denied=True,verified_files_preserved_as_immutable_copies=True)
        save(result_path,result)
        state["status"]="PASS"
        save(work / "state.private.json",state)
        print(json.dumps({"status":"PASS","restored_documents":expected,"private_originals":len(originals),
                          "ocr_text":True,"ungranted_reader_denied":True,"production_modified":False}))
    finally:
        docker(*compose,"stop")
        if old_running:
            docker("start",old)
        save(work / "maintenance.private.json",{"old_clone_was_running":old_running,"restart_required":False})


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "web-restore-error.private.json",{"type":type(exc).__name__,"traceback":traceback.format_exc()})
        print(json.dumps({"status":"FAIL","error_type":type(exc).__name__,"details":"private"}))
        raise SystemExit(1) from None
