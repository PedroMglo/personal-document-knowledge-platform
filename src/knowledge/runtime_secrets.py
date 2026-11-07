"""Load private per-service environment references from a mounted JSON secret."""

import json
import os
import re
from pathlib import Path


def load_runtime_secrets():
    value = os.environ.get("KNOWLEDGE_RUNTIME_ENV_FILE")
    if not value:
        return
    path = Path(value)
    if path.is_symlink() or path.stat().st_mode & 0o077 or path.stat().st_size > 131072:
        raise ValueError("Runtime secret must be a private, bounded regular file")
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError("Runtime secret must contain an environment mapping")
    for key, item in data.items():
        if (
            not re.fullmatch(r"[A-Z][A-Z0-9_]+", key)
            or not isinstance(item, str)
            or key in {"PATH", "HOME", "PYTHONPATH", "PYTHONHOME", "LD_PRELOAD", "LD_LIBRARY_PATH"}
            or "\x00" in item
        ):
            raise ValueError("Invalid runtime environment reference")
    os.environ.update(data)
