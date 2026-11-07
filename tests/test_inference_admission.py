"""Private inputs never reach a runtime whose model/GPU proof failed."""

import pytest

from knowledge import inference_relay as relay


@pytest.mark.parametrize("path,model,field", [
    ("/api/generate", "qwen3:8b", "prompt"),
    ("/api/embed", "qwen3-embedding:0.6b", "input"),
])
def test_no_gpu_only_synthetic_warmup_is_forwarded(path, model, field, monkeypatch):
    calls = []

    def call(endpoint, body=None):
        if endpoint == "/api/tags":
            return {"models": [{"name": model, "digest": relay.MODELS[model]}]}
        if endpoint == "/api/ps":
            return {"models": []}
        calls.append(body)
        return {}

    monkeypatch.setattr(relay, "call", call)
    with pytest.raises(RuntimeError, match="GPU required"):
        relay.infer(path, {"model": model, field: "synthetic private input must not be forwarded"})
    assert len(calls) == 1 and "private input" not in str(calls)
    assert calls[0]["options"]["num_gpu"] == 999


def test_wrong_digest_denies_before_any_inference_or_warmup(monkeypatch):
    calls = []

    def call(path, body=None):
        calls.append(path)
        return {"models": [{"name": "qwen3:8b", "digest": "0" * 64}]}

    monkeypatch.setattr(relay, "call", call)
    with pytest.raises(RuntimeError, match="Pinned model"):
        relay.infer("/api/generate", {"model": "qwen3:8b", "prompt": "synthetic"})
    assert calls == ["/api/tags"]
