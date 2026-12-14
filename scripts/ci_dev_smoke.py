"""Exercise the candidate image on synthetic data with PostgreSQL, REST and MCP."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import secrets
import socket
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from psycopg.conninfo import conninfo_to_dict

from knowledge.db import connection
from scripts.ci_airflow_fixture import DETAILS, PAPERLESS_TOKEN, paperless_fixture, seed

NATIVE_RUNTIME_PROBE = """
from importlib.metadata import distributions
from importlib.util import find_spec
from pathlib import Path

assert {path.name for path in Path('/app/src').iterdir()} == {'knowledge', 'pdkp_paperless'}
assert all(path.is_file() and path.suffix == '.py' for path in Path('/app/src/knowledge').iterdir())
assert {path.name for path in Path('/app/src/pdkp_paperless').iterdir()} == {'__init__.py'}
assert {path.name for path in Path('/app/web').iterdir()} == {'app.js', 'index.html', 'style.css'}
assert not Path('/app/vendor').exists()
assert 'pif-sdk' not in {distribution.metadata['Name'].lower().replace('_', '-') for distribution in distributions()}
excluded = ('ai_contract', 'ai_grounding', 'airflow_backup_cycle', 'airflow_recovery', 'backup', 'catalogue',
            'cli', 'contracts', 'diagnostics', 'domain_delivery', 'indexing', 'inference_relay', 'inference_runtime',
            'legacy_knowledge', 'operator', 'paperless_admin', 'pif_delivery', 'pif_sync', 'pif_templates', 'sync')
assert find_spec('pif_sdk') is None
assert all(find_spec(f'knowledge.{module}') is None for module in excluded)
"""


def free_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def smoke(image, output, dsn, commit):
    info = conninfo_to_dict(dsn)
    assert (info.get("host") == "127.0.0.1" and info.get("hostaddr", "127.0.0.1") == "127.0.0.1"
            and re.fullmatch(r"pdkp_ci_[a-z0-9_]{1,42}", info["dbname"]))
    assert re.fullmatch(r"[a-f0-9]{40}", commit)
    with connection(dsn) as conn:
        count = conn.execute(
            "SELECT count(*) AS n FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')"
        ).fetchone()["n"]
        assert count == 0, "Dev smoke requires an empty disposable CI database"
    config, domain_dsns = seed(dsn, info["dbname"])
    api, mcp = free_port(), free_port()
    assert api != mcp
    names = []
    with tempfile.TemporaryDirectory(prefix="pdkp-ci-") as temporary, paperless_fixture() as (paperless, visible):
        directory = Path(temporary)
        # CI uid may differ from production UID1000. All mounts remain private.
        token = secrets.token_urlsafe(40)
        identity = {
            "identities": [
                {
                    "id": "ci-reader",
                    "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "domains": ["home"],
                    "scopes": ["admin", "read"],
                    "paperless_token_env": "CI_PAPERLESS_TOKEN",
                    "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                }
            ]
        }
        files = {
            "domains.json": config,
            "identities.json": identity,
            "api.json": {"CONTROL_DATABASE_URL": dsn, **domain_dsns,
                         "PAPERLESS_API_BASE": paperless, "CI_PAPERLESS_TOKEN": PAPERLESS_TOKEN},
            "mcp.json": {"KNOWLEDGE_API_BASE": f"http://127.0.0.1:{api}"},
        }
        for name, value in files.items():
            (directory / name).write_text(json.dumps(value))
            (directory / name).chmod(0o600)

        def docker(*args):
            result = subprocess.run(["docker", *args], capture_output=True, timeout=180)
            if result.returncode:
                raise RuntimeError("Synthetic dev Docker operation failed")
            return result.stdout

        metadata = json.loads(docker("image", "inspect", image))[0]
        image_config = metadata["Config"]
        assert image_config["User"] == "1000:1000" and not image_config.get("Volumes")
        assert image_config["Entrypoint"] == ["python", "-m", "knowledge.serving"]
        assert image_config["Labels"]["org.opencontainers.image.revision"] == commit
        docker("run", "--rm", "--network", "none", "--read-only", "--entrypoint", "python", metadata["Id"], "-c",
               NATIVE_RUNTIME_PROBE)
        try:
            for kind, port, command in [("api", api, "serve"), ("mcp", mcp, "mcp-http")]:
                name = "pdkp-ci-" + secrets.token_hex(6) + "-" + kind
                args = [
                    "run",
                    "--detach",
                    "--rm",
                    "--pull",
                    "never",
                    "--name",
                    name,
                    "--network",
                    "host",
                    "--read-only",
                    "--init",
                    "--user",
                    f"{os.getuid()}:{os.getgid()}",
                    "--cap-drop",
                    "ALL",
                    "--security-opt",
                    "no-new-privileges:true",
                    "--pids-limit",
                    "128",
                    "--memory",
                    "1g",
                    "--tmpfs",
                    "/tmp:rw,noexec,nosuid,size=128m",
                ]
                for source, target in [
                    ("domains.json", "domains.json"),
                    ("identities.json", "identities.json"),
                    (kind + ".json", "runtime.json"),
                ]:
                    args += ["--mount", f"type=bind,src={directory / source},dst=/run/ci/{target},readonly"]
                args += [
                    "--env",
                    "KNOWLEDGE_CONFIG=/run/ci/domains.json",
                    "--env",
                    "KNOWLEDGE_IDENTITIES_FILE=/run/ci/identities.json",
                    "--env",
                    "KNOWLEDGE_RUNTIME_ENV_FILE=/run/ci/runtime.json",
                    metadata["Id"],
                    command,
                    "--port",
                    str(port),
                ]
                docker(*args)
                names.append(name)
            with httpx.Client(trust_env=False, timeout=3) as client:
                api_base = f"http://127.0.0.1:{api}"
                bearer = {"Authorization": "Bearer " + token}
                for port, path, status in [(api, "/healthz", 200), (mcp, "/mcp", 401)]:
                    for _ in range(60):
                        try:
                            if client.get(f"http://127.0.0.1:{port}" + path).status_code == status:
                                break
                        except httpx.HTTPError:
                            pass
                        time.sleep(1)
                    else:
                        raise RuntimeError("Synthetic dev readiness failed")
                docker("exec", names[0], "python", "-m", "knowledge.serving", "check-index")
                assert client.get(f"http://127.0.0.1:{api}/v1/domains").status_code == 401
                assert client.get(f"http://127.0.0.1:{api}/v1/session").status_code == 401
                session = client.get(f"{api_base}/v1/session", headers=bearer)
                session.raise_for_status()
                assert session.json() == {"scopes": ["admin", "read"], "paperless_url": None}
                response = client.get(f"{api_base}/v1/domains", headers=bearer)
                response.raise_for_status()
                assert [item["id"] for item in response.json()] == ["home"]
                status = client.get(f"{api_base}/v1/status", headers=bearer).raise_for_status().json()
                assert status["orchestrator"] == "airflow" and status["last_checks"][0]["last_verified_at"]
                schema = client.get(f"{api_base}/v1/openapi.json", headers=bearer).raise_for_status().json()
                review = schema["components"]["schemas"]["IndexedDocumentaryReview"]
                assert "index_batch_id" in review["required"]
                assert {"pif_project", "pif_pipeline", "pif_target", "extraction_run_id"}.isdisjoint(review["properties"])
                evidence = client.get(f"{api_base}/v1/domains/home/sources/1", headers=bearer).raise_for_status().json()
                assert evidence["chunks"][0]["excerpt"] == DETAILS[1]["content"]
                assert client.get(f"{api_base}/v1/domains/home/sources/2", headers=bearer).status_code == 403
                assert client.get(f"{api_base}/v1/domains/personal/sources/1", headers=bearer).status_code == 403

            async def protocol():
                async with httpx.AsyncClient(
                    headers={"Authorization": "Bearer " + token}, trust_env=False
                ) as client:
                    async with streamable_http_client(
                        f"http://127.0.0.1:{mcp}/mcp", http_client=client
                    ) as streams:
                        async with ClientSession(streams[0], streams[1]) as session:
                            await session.initialize()
                            tools = await session.list_tools()
                            assert len(tools.tools) == 9
                            reply = await session.call_tool("list_knowledge_domains", {})
                            assert not reply.isError
                            evidence = {"domain": "home", "paperless_document_id": 1}
                            assert not (await session.call_tool("get_document_evidence", evidence)).isError
                            assert (await session.call_tool("get_document_evidence", evidence | {"domain": "personal"})).isError
                            visible.remove(1)
                            assert (await session.call_tool("get_document_evidence", evidence)).isError
                            response = await client.get(f"{api_base}/v1/domains/home/sources/1")
                            assert response.status_code == 403
                            return len(tools.tools)

            result = {
                "status": "PASS",
                "image_id": metadata["Id"],
                "revision": commit,
                "real_postgresql": True,
                "rest_authenticated": True,
                "session_capabilities_verified": True,
                "anonymous_denied": True,
                "mcp_tools": asyncio.run(protocol()),
                "private_data_used": False,
                "inference_executed": False,
                "airflow_status": True,
                "native_source_read": True,
                "legacy_source_hidden": True,
                "source_revocation": True,
                "cross_domain_denied": True,
                "no_pif_runtime": True,
                "scope": "synthetic-dev-airflow-runtime-smoke",
            }
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(result, indent=2) + "\n")
            print(json.dumps(result))
        finally:
            for name in reversed(names):
                docker("stop", "--time", "20", name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    smoke(args.image, args.output, os.environ["PDKP_CI_DATABASE_URL"], args.commit)


if __name__ == "__main__":
    main()
