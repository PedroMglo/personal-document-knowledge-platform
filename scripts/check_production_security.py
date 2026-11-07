"""Real mTLS and privilege checks of the newly approved production objects only."""

import json
import subprocess

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from scripts.e2e_pif_prepare import save
from scripts.production_databases import DIRECTORY, STATE


def main():
    state = json.loads(STATE.read_text())
    env = state["environment"]
    results = {}
    for name, key in [("control", "CONTROL_DATABASE_URL"), ("home", "HOME_DATABASE_URL"), ("personal", "PERSONAL_DATABASE_URL")]:
        dsn = env[key]
        with psycopg.connect(dsn, connect_timeout=5) as conn:
            ssl, version = conn.execute("SELECT ssl,version FROM pg_stat_ssl WHERE pid=pg_backend_pid()").fetchone()
            assert ssl and version == "TLSv1.3"
            assert not any(conn.execute("SELECT rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_roles WHERE rolname=current_user").fetchone())
            assert not conn.execute("SELECT has_database_privilege(current_user,current_database(),'CREATE')").fetchone()[0]
            if name == "home":
                try:
                    conn.execute("CREATE TABLE core.pdkp_forbidden_ddl_probe(id integer)")
                except psycopg.errors.InsufficientPrivilege:
                    conn.rollback()
                else:
                    conn.rollback()
                    raise AssertionError("Runtime unexpectedly permits DDL")
        results[name] = {"tls13": True, "privileged_flags": False, "database_ddl": False}
    params = conninfo_to_dict(env["HOME_DATABASE_URL"])
    try:
        with psycopg.connect(make_conninfo(**dict(params, dbname="personal_knowledge")), connect_timeout=5):
            raise AssertionError("Cross-domain database access unexpectedly allowed")
    except psycopg.OperationalError as exc:
        save(DIRECTORY / "cross-domain-denial.private.json", {"type": type(exc).__name__, "message": str(exc)})
        assert "permission denied for database" in str(exc).lower()
    params.update(sslcert=str(DIRECTORY / "tls/pdkp_personal_runtime/tls.crt"),
                  sslkey=str(DIRECTORY / "tls/pdkp_personal_runtime/tls.key"))
    try:
        with psycopg.connect(make_conninfo(**params), connect_timeout=5):
            raise AssertionError("A different role's certificate unexpectedly authenticated")
    except psycopg.OperationalError as exc:
        save(DIRECTORY / "certificate-identity-denial.private.json", {"type": type(exc).__name__, "message": str(exc)})
        # PostgreSQL may mask a verify-full CN mismatch as generic password
        # authentication failure. The positive control used identical connection
        # parameters/password; only the verified client cert/key pair changed.
        assert any(message in str(exc).lower() for message in [
            "certificate authentication failed", "password authentication failed",
        ])
    code = """
import os,json
from pathlib import Path
for name in ['PAPERLESS_SECRET_KEY','PAPERLESS_DBPASS']:
    os.environ[name]=Path(os.environ[name+'_FILE']).read_text().strip()
os.environ.setdefault('DJANGO_SETTINGS_MODULE','paperless.settings')
import django; django.setup()
from django.conf import settings
from django.db import connection
with connection.cursor() as c:
    c.execute('SELECT current_database(),current_user')
    database,user=c.fetchone()
    c.execute('SELECT ssl,version FROM pg_stat_ssl WHERE pid=pg_backend_pid()')
    ssl,version=c.fetchone()
options=settings.DATABASES['default']['OPTIONS']
print(json.dumps({'correct_database':database=='paperless','dedicated_role':user=='paperless_app',
                 'tls13':ssl and version=='TLSv1.3','verify_full':options.get('sslmode')=='verify-full'}))
"""
    result = subprocess.run(["docker", "exec", "pdkp-production-paperless-1", "python", "-c", code], capture_output=True)
    assert result.returncode == 0
    paperless = json.loads(result.stdout)
    assert all(paperless.values())
    report = {"status": "PASS", "runtime_roles": results, "paperless_actual_connection": paperless,
              "cross_domain_database_denied": True, "certificate_role_impersonation_denied": True,
              "runtime_ddl_denied": True, "persistent_test_rows_created": False,
              "server_configuration_changed": False}
    save(DIRECTORY / "security-verification.private.json", report)
    print(json.dumps(report))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(DIRECTORY / "security-error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
