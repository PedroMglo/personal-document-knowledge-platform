"""Use the approved GPU relay over its authenticated local worker socket."""

import http.client
import json
import math
import socket
import stat
import struct
from dataclasses import dataclass
from pathlib import Path

from .model_policy import CHAT_MODEL, EMBEDDING_DIMENSIONS, EMBEDDING_MODEL, MODELS, input_digest

MAX_REPLY_BYTES = 8 * 1024 * 1024
MAX_EMBEDDING_BATCH = 32
CREDENTIALS = struct.Struct("iII")


class PrivateInferenceUnavailable(RuntimeError):
    """Redacted failure suitable for an Airflow task log."""


@dataclass(frozen=True)
class GPUReceipt:
    model: str
    revision: str
    input_sha256: str
    vram_bytes: int


def extraction_request(*, instructions: str, text: str, physical_page: int, schema: dict) -> dict:
    return {
        "model": CHAT_MODEL, "stream": False, "think": False, "format": schema,
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": json.dumps({"physical_page": physical_page, "text": text}, ensure_ascii=False)},
        ],
        "options": {"temperature": 0, "num_ctx": 6144, "num_predict": 1600},
    }


def embedding_request(texts: list[str]) -> dict:
    if not 1 <= len(texts) <= MAX_EMBEDDING_BATCH:
        raise ValueError("The GPU embedding batch size is outside the configured bounds")
    return {"model": EMBEDDING_MODEL, "input": texts, "truncate": False, "options": {"num_ctx": 6144}}


class RelayConnection(http.client.HTTPConnection):
    def __init__(self, path: Path, relay_uid: int, timeout: int):
        super().__init__("localhost", timeout=timeout)
        self.path = path
        self.relay_uid = relay_uid

    def connect(self):
        parent = self.path.parent.stat()
        endpoint = self.path.lstat()
        if (parent.st_uid != self.relay_uid or parent.st_mode & 0o022 or not stat.S_ISSOCK(endpoint.st_mode)
                or endpoint.st_uid != self.relay_uid or endpoint.st_mode & 0o007):
            raise PrivateInferenceUnavailable("GPU relay socket permissions could not be verified")
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(self.timeout)
            connection.connect(self.path.as_posix())
            _, uid, _ = CREDENTIALS.unpack(
                connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, CREDENTIALS.size)
            )
            if uid != self.relay_uid:
                raise PrivateInferenceUnavailable("GPU relay peer identity did not match the reviewed identity")
        except BaseException:
            connection.close()
            raise
        self.sock = connection


class PrivateGPU:
    def __init__(self, path: Path, *, relay_uid: int, timeout: int = 300):
        if (not path.is_absolute() or path.parent.is_symlink() or type(relay_uid) is not int or relay_uid < 1
                or type(timeout) is not int or not 1 <= timeout <= 600):
            raise ValueError("An approved local GPU relay and finite timeout are required")
        self.path = path
        self.relay_uid = relay_uid
        self.timeout = timeout

    def _request(self, endpoint: str, payload: dict | None = None) -> dict:
        connection = RelayConnection(self.path, self.relay_uid, self.timeout)
        try:
            body = json.dumps(payload, allow_nan=False).encode() if payload is not None else None
            connection.request(
                "GET" if body is None else "POST", endpoint, body=body,
                headers={"Content-Type": "application/json"},
            )
            with connection.getresponse() as response:
                if response.status != 200:
                    raise PrivateInferenceUnavailable("The private GPU relay rejected the operation")
                data = response.read(MAX_REPLY_BYTES + 1)
            if len(data) > MAX_REPLY_BYTES:
                raise PrivateInferenceUnavailable("The private GPU response exceeded the size limit")
            value = json.loads(data)
            if not isinstance(value, dict):
                raise ValueError()
            return value
        except (OSError, ValueError, http.client.HTTPException):
            raise PrivateInferenceUnavailable("The private GPU relay response could not be verified") from None
        finally:
            connection.close()

    def verify_models(self, *, generation: bool) -> None:
        required = {EMBEDDING_MODEL: "embedding"}
        if generation:
            required[CHAT_MODEL] = "completion"
        models = self._request("/api/tags").get("models")
        if not isinstance(models, list):
            raise PrivateInferenceUnavailable("The private GPU relay did not identify its models")
        for model, capability in required.items():
            pinned = [item for item in models if isinstance(item, dict) and item.get("name") == model]
            if len(pinned) != 1 or pinned[0].get("digest") != MODELS[model]:
                raise PrivateInferenceUnavailable("The reviewed GPU model revision is unavailable")
            details = self._request("/api/show", {"model": model})
            capabilities = details.get("capabilities")
            if (details.get("remote_host") or details.get("remote_model") or not isinstance(capabilities, list)
                    or capability not in capabilities):
                raise PrivateInferenceUnavailable("The reviewed GPU model capability is unavailable")

    def _infer(self, endpoint: str, payload: dict):
        result = self._request(endpoint, payload)
        proof = result.get("_local_gpu")
        model = payload["model"]
        revision = MODELS[model]
        checksum = input_digest(payload)
        vram = proof.get("size_vram") if isinstance(proof, dict) else None
        if (type(vram) is not int or vram < 1 or proof.get("gpu_verified") is not True
                or proof.get("input_sha256") != checksum or proof.get("model_revision") != revision
                or result.get("model") != model):
            raise PrivateInferenceUnavailable("GPU residency, model revision or request evidence did not match")
        return result, GPUReceipt(model, revision, checksum, vram)

    def extract(self, *, instructions: str, text: str, physical_page: int, schema: dict):
        answer, proof = self._infer("/api/chat", extraction_request(
            instructions=instructions, text=text, physical_page=physical_page, schema=schema,
        ))
        if answer.get("done") is not True or answer.get("done_reason") != "stop":
            raise PrivateInferenceUnavailable("The private model did not complete its structured response")
        message = answer.get("message")
        try:
            if not isinstance(message, dict) or message.get("role") != "assistant" or message.get("tool_calls"):
                raise ValueError()
            return json.loads(message.get("content")), proof
        except (ValueError, TypeError):
            raise PrivateInferenceUnavailable("The private model did not return documentary JSON") from None

    def embed(self, texts: list[str]):
        answer, proof = self._infer("/api/embed", embedding_request(texts))
        vectors = answer.get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise PrivateInferenceUnavailable("The private model returned an incomplete embedding batch")
        return tuple(self._vector(row) for row in vectors), proof

    @staticmethod
    def _vector(row):
        if not isinstance(row, list) or len(row) != EMBEDDING_DIMENSIONS or any(
            type(value) not in (int, float) for value in row
        ):
            raise PrivateInferenceUnavailable("The private embedding dimension or values did not match")
        try:
            norm = math.hypot(*row)
        except OverflowError:
            raise PrivateInferenceUnavailable("The private embeddings did not provide a usable representation") from None
        if norm <= 0 or not math.isfinite(norm):
            raise PrivateInferenceUnavailable("The private embeddings did not provide a usable representation")
        return tuple(value / norm for value in row)
