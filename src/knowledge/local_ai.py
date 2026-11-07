"""Local generation only. No provider discovery, model download, tools or fallback."""

from __future__ import annotations

import json
import os
import time
from urllib.parse import urlparse

import httpx
from jsonschema import Draft202012Validator

from .config import LocalLLMConfig
from .ollama_gpu import gpu_state, prepare_gpu


class LocalAIUnavailable(RuntimeError):
    pass


def ollama_base(endpoint_env: str) -> str:
    """Resolve only an explicitly configured numeric loopback inference URL."""
    try:
        parsed = urlparse(os.environ.get(endpoint_env, "").rstrip("/"))
        valid_port = parsed.port is None or 1 <= parsed.port <= 65535
    except ValueError:
        raise LocalAIUnavailable("Explicit loopback inference required") from None
    if (
        parsed.scheme not in {"http", "https"}
        or parsed.hostname not in {"127.0.0.1", "::1"}
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or not valid_port
    ):
        raise LocalAIUnavailable("Explicit loopback inference required")
    return parsed.geturl()


def generate(config: LocalLLMConfig, messages: list[dict], schema: dict):
    base = ollama_base(config.endpoint_env)
    started = time.monotonic()
    try:
        with httpx.Client(
            base_url=base, timeout=300, trust_env=False, follow_redirects=False
        ) as client:
            response = client.get("/api/tags")
            response.raise_for_status()
            installed = {model["name"]: model for model in response.json()["models"]}
            if installed.get(config.model, {}).get("digest") != config.revision:
                raise LocalAIUnavailable("Pinned local model unavailable")
            show = client.post("/api/show", json={"model": config.model})
            show.raise_for_status()
            metadata = show.json()
            if (
                metadata.get("remote_host")
                or metadata.get("remote_model")
                or "completion" not in metadata.get("capabilities", [])
            ):
                raise LocalAIUnavailable("Remote or incompatible model refused")
            options, warmups, _ = prepare_gpu(
                client, config.model, config.revision, context=config.context, layers=config.gpu_layers
            )
            response = client.post(
                "/api/chat",
                json={
                    "model": config.model,
                    "stream": False,
                    "think": False,
                    "format": schema,
                    "messages": messages,
                    "options": {
                        **options,
                        "temperature": 0,
                        "num_ctx": config.context,
                        "num_predict": config.max_output,
                    },
                    "keep_alive": "30s",
                },
            )
            response.raise_for_status()
            body = response.json()
            if (
                body.get("done") is not True
                or body.get("done_reason") != "stop"
                or body.get("model") != config.model
            ):
                raise LocalAIUnavailable("Local inference incomplete or wrong model")
            gpu = gpu_state(client, config.model, config.revision)
        output = json.loads(body["message"]["content"])
        if list(Draft202012Validator(schema).iter_errors(output)):
            raise LocalAIUnavailable("Local output schema invalid")
        metrics = {
            "model": config.model,
            "model_revision": config.revision,
            "inference_calls": 1,
            "input_tokens": body.get("prompt_eval_count"),
            "output_tokens": body.get("eval_count"),
            "elapsed_seconds": time.monotonic() - started,
            "json_valid": True,
            **gpu,
            "gpu_preload_calls": warmups,
        }
        return output, metrics
    except LocalAIUnavailable:
        raise
    except httpx.HTTPStatusError as exc:
        raise LocalAIUnavailable("Local runtime HTTP failure " + str(exc.response.status_code)) from None
    except json.JSONDecodeError:
        raise LocalAIUnavailable("Local output JSON invalid") from None
    except (KeyError, TypeError):
        raise LocalAIUnavailable("Local runtime protocol invalid") from None
    except Exception:
        raise LocalAIUnavailable("Local inference failed; no fallback") from None
