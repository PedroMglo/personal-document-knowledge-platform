#!/usr/bin/env python3
"""Read-only, sanitized local preflight. Does not read credentials or change services."""

import json
import shutil
import socket
import subprocess

result = {"tools": {x: bool(shutil.which(x)) for x in ["docker", "psql", "uv", "tailscale"]}}
result["ports"] = {}
for port in (5432, 8000, 18080, 18081, 18082, 55439):
    with socket.socket() as sock:
        result["ports"][str(port)] = "listening" if sock.connect_ex(("127.0.0.1", port)) == 0 else "closed"
result["free_disk_bytes"] = shutil.disk_usage(".").free
try:
    run = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}\t{{.Image}}\t{{.Ports}}"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    result["containers"] = run.stdout.splitlines() if run.returncode == 0 else "unavailable"
except (OSError, subprocess.TimeoutExpired):
    result["containers"] = "unavailable"
print(json.dumps(result, indent=2))
