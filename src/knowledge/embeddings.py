from __future__ import annotations

import math
import os
from functools import lru_cache

from .config import EmbeddingConfig


def model_key(config: EmbeddingConfig) -> str:
    return f"{config.provider}:{config.model}@{config.revision}:{config.dimension}"


@lru_cache(maxsize=4)
def load_model(path: str):
    from model2vec import StaticModel

    # Local files only. Download is an explicit operator step, never a request side effect.
    return StaticModel.from_pretrained(path)


def ollama_vectors(texts: list[str], config: EmbeddingConfig):
    import httpx

    from .local_ai import ollama_base

    base = ollama_base(config.endpoint_env)
    with httpx.Client(base_url=base, timeout=180, trust_env=False, follow_redirects=False) as client:
        tags = client.get("/api/tags")
        tags.raise_for_status()
        installed = {item["name"]: item for item in tags.json()["models"]}
        if installed.get(config.model, {}).get("digest") != config.revision:
            raise ValueError("Installed embedding model digest does not match policy")
        show = client.post("/api/show", json={"model": config.model})
        show.raise_for_status()
        metadata = show.json()
        if (
            metadata.get("remote_host")
            or metadata.get("remote_model")
            or "embedding" not in metadata.get("capabilities", [])
        ):
            raise ValueError("Remote or nonembedding model refused")
        from .ollama_gpu import gpu_state, prepare_gpu

        options, _, _ = prepare_gpu(
            client, config.model, config.revision, embedding=True, layers=config.gpu_layers
        )
        response = client.post(
            "/api/embed",
            json={
                "model": config.model,
                "input": texts,
                "truncate": False,
                "keep_alive": "30s",
                "options": options,
            },
        )
        response.raise_for_status()
        gpu_state(client, config.model, config.revision)
        vectors = response.json().get("embeddings")
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise ValueError("Incomplete local embedding response")
        return vectors


def embed(texts: list[str], config: EmbeddingConfig, *, query=False) -> list[list[float]]:
    from .local_ai import LocalAIUnavailable

    try:
        return _embed(texts, config, query=query)
    except LocalAIUnavailable:
        raise
    except (ImportError, OSError, KeyError, ValueError, RuntimeError):
        raise LocalAIUnavailable("Approved local embedding unavailable; no fallback") from None
    except Exception as exc:
        # Provider transport errors are sanitized too, never returned as an
        # unhandled traceback or used to choose another inference provider.
        import httpx

        if isinstance(exc, httpx.HTTPError):
            raise LocalAIUnavailable("Approved local embedding unavailable; no fallback") from None
        raise


def _embed(texts: list[str], config: EmbeddingConfig, *, query=False) -> list[list[float]]:
    if not texts:
        return []
    texts = [config.query_prefix + text if query else text for text in texts]
    if config.provider == "ollama":
        vectors = ollama_vectors(texts, config)
    elif config.provider == "model2vec":
        vectors = model2vec_vectors(texts, config)
    else:
        raise ValueError("Unsupported local embedding provider")
    result = []
    for vector in vectors:
        values = [float(x) for x in vector]
        if len(values) != config.dimension or any(not math.isfinite(x) for x in values):
            raise ValueError("Invalid embedding dimension or values")
        norm = math.sqrt(sum(x * x for x in values))
        if norm == 0:
            raise ValueError("Empty semantic representation")
        result.append([x / norm for x in values])
    return result


def model2vec_vectors(texts: list[str], config: EmbeddingConfig):
    path = os.environ[config.path_env]
    import json
    from pathlib import Path

    manifest = json.loads((Path(path) / "knowledge-model.json").read_text())
    if manifest != {"model": config.model, "revision": config.revision}:
        raise ValueError("Local model does not match pinned registry revision")
    return load_model(path).encode(texts)


def vector_literal(vector: list[float]) -> str:
    return "[" + ",".join(str(x) for x in vector) + "]"
