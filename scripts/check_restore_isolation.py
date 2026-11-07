"""Verify actual Redis peer, database, volumes and converter isolation locally."""

import json
import os
import subprocess

from scripts.e2e_pif_prepare import save
from scripts.e2e_private_restore_v4 import DIRECTORY, STATE


def main():
    os.umask(0o077)
    project = "pdkp-restore-v4"
    internal = project + "_internal"
    state = json.loads(STATE.read_text())

    def inspect(kind, name):
        return json.loads(subprocess.check_output(["docker", kind, "inspect", name]))[0]

    paperless = inspect("container", project + "-paperless-1")
    broker = inspect("container", project + "-broker-1")
    expected = {"broker": broker["NetworkSettings"]["Networks"][internal]["IPAddress"]}
    report = {"internal_network": inspect("network", internal)["Internal"]}
    for service in ["broker", "tika", "gotenberg"]:
        info = inspect("container", project + "-" + service + "-1")
        networks = info["NetworkSettings"]["Networks"]
        expected[service] = networks[internal]["IPAddress"]
        report[service + "_internal_only"] = set(networks) == {internal}
        report[service + "_no_published_ports"] = not bool(info["HostConfig"]["PortBindings"])
    code = """
import os,json,socket,urllib.parse
os.environ.setdefault('DJANGO_SETTINGS_MODULE','paperless.settings')
import django
django.setup()
from django.conf import settings
import redis
connection=redis.Redis.from_url(settings.CELERY_BROKER_URL).connection_pool.get_connection()
connection.connect()
peer=connection._sock.getpeername()[0]
connection.disconnect()
endpoints={name:urllib.parse.urlsplit(os.environ[name]).hostname for name in ['PAPERLESS_TIKA_ENDPOINT','PAPERLESS_TIKA_GOTENBERG_ENDPOINT']}
print(json.dumps({'broker_peer':peer,'database':settings.DATABASES['default']['NAME'],
                 'tika_ip':socket.gethostbyname(endpoints['PAPERLESS_TIKA_ENDPOINT']),
                 'gotenberg_ip':socket.gethostbyname(endpoints['PAPERLESS_TIKA_GOTENBERG_ENDPOINT'])}))
"""
    result = subprocess.run(
        ["docker", "exec", project + "-paperless-1", "python", "-c", code], capture_output=True
    )
    if result.returncode:
        save(
            DIRECTORY / "isolation-probe-error.private.json",
            {
                "stdout": result.stdout.decode(errors="replace"),
                "stderr": result.stderr.decode(errors="replace"),
            },
        )
        raise RuntimeError("Actual runtime isolation probe failed")
    actual = json.loads(result.stdout)
    report["actual_broker_peer_matches_restore"] = actual["broker_peer"] == expected["broker"]
    report["actual_database_matches_restore"] = actual["database"] == state["restored_databases"]["paperless"]
    report["actual_converter_dns_matches_restore"] = (
        actual["tika_ip"] == expected["tika"] and actual["gotenberg_ip"] == expected["gotenberg"]
    )
    files = {
        "/usr/src/paperless/" + name: "paperless_" + name for name in ["media", "data", "consume", "export"]
    }
    report["archive_mounts_are_restored_copies"] = all(
        mount["Source"] == str(DIRECTORY / "verified" / files[mount["Destination"]])
        for mount in paperless["Mounts"]
        if mount["Destination"] in files
    )
    report["api_loopback_only"] = all(
        p["HostIp"] == "127.0.0.1" for p in paperless["HostConfig"]["PortBindings"]["8000/tcp"]
    )
    assert all(report.values()), "Restore isolation check failed"
    report["status"] = "PASS"
    save(DIRECTORY / "isolation.private.json", report)
    print(json.dumps(report), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
