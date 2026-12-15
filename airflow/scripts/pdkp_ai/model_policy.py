"""Model identities shared by the GPU admission relay and its clients."""

import hashlib
import json

CHAT_MODEL = "qwen3:8b"
EMBEDDING_MODEL = "qwen3-embedding:0.6b"
EMBEDDING_DIMENSIONS = 1024
MODELS = {
    CHAT_MODEL: "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
    EMBEDDING_MODEL: "ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d",
}
EMBEDDING_KEY = f"ollama:{EMBEDDING_MODEL}@{MODELS[EMBEDDING_MODEL]}:{EMBEDDING_DIMENSIONS}"


def input_digest(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()
