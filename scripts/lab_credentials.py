"""Private credentials for the existing project lab; never personal PostgreSQL."""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATH = ROOT / "local/lab.database.private.json"


def load():
    if not PATH.exists():
        return None
    if PATH.stat().st_mode & 0o077:
        raise RuntimeError("Private lab credentials require mode 0600")
    data = json.loads(PATH.read_text())
    if data.get("cluster") != "127.0.0.1:55439" or data.get("version") != 1:
        raise RuntimeError("Wrong project database credential scope")
    return data
