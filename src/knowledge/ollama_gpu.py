"""GPU admission for local Ollama, before private input is sent."""


class OllamaGPUUnavailable(RuntimeError):
    pass


def gpu_state(client, model, revision):
    response = client.get("/api/ps")
    response.raise_for_status()
    for row in response.json().get("models", []):
        if (
            row.get("name", row.get("model")) == model
            and row.get("digest") == revision
            and row.get("size_vram", 0) > 0
        ):
            return {"gpu_verified": True, "gpu_vram_bytes": row["size_vram"]}
    raise OllamaGPUUnavailable("Pinned model must be resident on GPU")


def prepare_gpu(client, model, revision, *, embedding=False, context=6144, layers=999):
    if layers < 1:
        raise OllamaGPUUnavailable("CPU inference is not authorized")
    options = {"num_gpu": layers, "num_ctx": context}
    try:
        return options, 0, gpu_state(client, model, revision)
    except OllamaGPUUnavailable:
        if embedding:
            response = client.post(
                "/api/embed",
                json={
                    "model": model,
                    "input": "synthetic GPU readiness check",
                    "options": options,
                    "keep_alive": "30s",
                },
            )
        else:
            response = client.post(
                "/api/generate",
                json={"model": model, "prompt": "", "stream": False, "options": options, "keep_alive": "30s"},
            )
        response.raise_for_status()
        return options, 1, gpu_state(client, model, revision)
