"""Synthetic dev deployment of one image, PostgreSQL and real REST/MCP clients.

Only an empty explicitly named CI database is migrated. No Paperless, model,
document, production profile or workstation configuration is loaded.
"""

import argparse
import asyncio
import hashlib
import json
import os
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

from knowledge.db import ROOT, connection, migrate


def free_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def smoke(image, output, dsn):
    info = conninfo_to_dict(dsn)
    assert info.get("host") == "127.0.0.1" and info["dbname"].startswith("pdkp_ci_")
    with connection(dsn) as conn:
        count = conn.execute(
            "SELECT count(*) AS n FROM information_schema.tables WHERE table_schema NOT IN ('pg_catalog','information_schema')"
        ).fetchone()["n"]
        assert count == 0, "Dev smoke requires an empty disposable CI database"
    migrate(dsn, info["dbname"], sorted((ROOT / "db/control").glob("*.sql")))
    api, mcp = free_port(), free_port()
    assert api != mcp
    names = []
    with tempfile.TemporaryDirectory(prefix="pdkp-ci-") as temporary:
        directory = Path(temporary)
        # CI uid may differ from production UID1000. All mounts remain private.
        token = secrets.token_urlsafe(40)
        config = {"version": 1, "default": "deny", "control_database": info["dbname"], "domains": []}
        identity = {
            "identities": [
                {
                    "id": "ci-reader",
                    "token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                    "domains": [],
                    "scopes": ["read"],
                    "paperless_token_env": "CI_UNUSED_SOURCE",
                    "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                }
            ]
        }
        files = {
            "domains.json": config,
            "identities.json": identity,
            "api.json": {"CONTROL_DATABASE_URL": dsn, "PAPERLESS_API_BASE": "http://127.0.0.1:9"},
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
        assert metadata["Config"]["User"] == "1000:1000" and not metadata["Config"].get("Volumes")
        try:
            for kind, port, command in [("api", api, "serve"), ("mcp", mcp, "mcp-http")]:
                name = "pdkp-ci-" + secrets.token_hex(6) + "-" + kind
                args = [
                    "run",
                    "--detach",
                    "--rm",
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
                    image,
                    command,
                    "--port",
                    str(port),
                ]
                docker(*args)
                names.append(name)
            with httpx.Client(trust_env=False, timeout=3) as client:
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
                assert client.get(f"http://127.0.0.1:{api}/v1/domains").status_code == 401
                assert client.get(f"http://127.0.0.1:{api}/v1/session").status_code == 401
                session = client.get(
                    f"http://127.0.0.1:{api}/v1/session", headers={"Authorization": "Bearer " + token}
                )
                session.raise_for_status()
                assert session.json() == {"scopes": ["read"], "paperless_url": None}
                response = client.get(
                    f"http://127.0.0.1:{api}/v1/domains", headers={"Authorization": "Bearer " + token}
                )
                response.raise_for_status()
                assert response.json() == []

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
                            return len(tools.tools)

            result = {
                "status": "PASS",
                "image_id": metadata["Id"],
                "real_postgresql": True,
                "rest_authenticated": True,
                "session_capabilities_verified": True,
                "anonymous_denied": True,
                "mcp_tools": asyncio.run(protocol()),
                "private_data_used": False,
                "inference_executed": False,
                "scope": "synthetic-dev-runtime-smoke; not local-GPU-E2E-certification",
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
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    smoke(args.image, args.output, os.environ["PDKP_CI_DATABASE_URL"])


if __name__ == "__main__":
    main()
