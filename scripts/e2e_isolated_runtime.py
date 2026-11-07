"""Container entrypoint: offline Ollama and a local, filesystem-scoped Unix channel."""

import json
import os
import socket
import subprocess
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import UnixStreamServer

IPC = Path("/ipc")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.forward(None)

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        if not 0 < size <= 20_000_000:
            self.send_error(413)
            return
        self.forward(self.rfile.read(size))

    def forward(self, data):
        allowed = {
            "/api/tags",
            "/api/version",
            "/api/ps",
            "/api/show",
            "/api/chat",
            "/api/generate",
            "/api/embed",
        }
        if self.path not in allowed:
            self.send_error(404)
            return
        try:
            request = urllib.request.Request(
                "http://127.0.0.1:11434" + self.path, data=data, headers={"Content-Type": "application/json"}
            )
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=300) as response:
                body = response.read(33_554_432)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except Exception:
            self.send_error(503, "Offline runtime unavailable")


class Server(UnixStreamServer, HTTPServer):
    def server_bind(self):
        UnixStreamServer.server_bind(self)
        self.server_name = "localhost"
        self.server_port = 0


def main():
    child = subprocess.Popen(["/usr/local/bin/ollama", "serve"])
    sock = socket.socket()
    sock.settimeout(1)
    probe = {
        "interfaces": os.listdir("/sys/class/net"),
        "outbound_errno": sock.connect_ex(("1.1.1.1", 443)),
        "routes": Path("/proc/net/route").read_text().count("\n") - 1,
        "cloud_disabled": os.environ.get("OLLAMA_NO_CLOUD") == "true",
    }
    sock.close()
    assert (
        probe["interfaces"] == ["lo"]
        and probe["routes"] == 0
        and probe["outbound_errno"] != 0
        and probe["cloud_disabled"]
    )
    path = IPC / "ollama.sock"
    path.unlink(missing_ok=True)
    server = Server(str(path), Handler)
    uid, gid = int(os.environ["IPC_UID"]), int(os.environ["IPC_GID"])
    os.chown(path, uid, gid)
    os.chmod(path, 0o600)
    evidence = IPC / "attestation.json"
    evidence.write_text(json.dumps(probe))
    os.chown(evidence, uid, gid)
    os.chmod(evidence, 0o600)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(
        json.dumps({"isolation": "PASS", "transport": "restricted Unix socket", "probe": probe}), flush=True
    )
    raise SystemExit(child.wait())


if __name__ == "__main__":
    main()
