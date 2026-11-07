"""Offline Ollama supervised through a restricted Unix socket, never TCP host ports."""

import json
import os
import socket
import subprocess
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn, UnixStreamServer

IPC = Path("/ipc")
PATHS = {"/api/tags", "/api/version", "/api/ps", "/api/show", "/api/chat", "/api/generate", "/api/embed"}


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

    def forward(self, body):
        if self.path not in PATHS:
            self.send_error(404)
            return
        try:
            request = urllib.request.Request("http://127.0.0.1:11434" + self.path, data=body,
                                             headers={"Content-Type": "application/json"})
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(request, timeout=1800) as response:
                data = response.read(33_554_432)
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.send_error(503, "Offline runtime unavailable")


class Server(ThreadingMixIn, UnixStreamServer, HTTPServer):
    daemon_threads = True

    def server_bind(self):
        UnixStreamServer.server_bind(self)
        self.server_name, self.server_port = "localhost", 0


def main():
    os.umask(0o077)
    if "--health" in sys.argv:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
            "http://127.0.0.1:11434/api/version", timeout=3
        ) as response:
            assert json.load(response)["version"] == "0.24.0"
        return
    with socket.socket() as probe_socket:
        probe_socket.settimeout(1)
        probe = {"interfaces": sorted(os.listdir("/sys/class/net")),
                 "routes": Path("/proc/net/route").read_text().count("\n") - 1,
                 "outbound_errno": probe_socket.connect_ex(("1.1.1.1", 443)),
                 "cloud_disabled": os.environ.get("OLLAMA_NO_CLOUD") == "true"}
    assert probe["interfaces"] == ["lo"] and probe["routes"] == 0
    assert probe["outbound_errno"] != 0 and probe["cloud_disabled"]
    path = IPC / "ollama.sock"
    path.unlink(missing_ok=True)
    server = Server(str(path), Handler)
    path.chmod(0o600)
    (IPC / "attestation.json").write_text(json.dumps(probe))
    child = subprocess.Popen(["/usr/local/bin/ollama", "serve"])
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(json.dumps({"isolation": "PASS", "transport": "Unix socket", **probe}), flush=True)
    raise SystemExit(child.wait())


if __name__ == "__main__":
    main()
