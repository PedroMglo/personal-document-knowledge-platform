import hashlib
import json

import pytest
from pydantic import ValidationError

from knowledge.pif_sync import Binding, PIFUnavailable, credential


def test_token_rotation_is_observed_without_process_restart_or_env_leak(tmp_path, monkeypatch):
    path = tmp_path / "runner.token"
    first, second = "synthetic-first-token-" + "a" * 32, "synthetic-rotated-token-" + "b" * 32
    path.write_text(first)
    path.chmod(0o600)
    assert credential(filename=str(path)) == first
    fresh = tmp_path / "new.token"
    fresh.write_text(second)
    fresh.chmod(0o600)
    fresh.replace(path)
    assert credential(filename=str(path)) == second
    assert second not in __import__("os").environ.values()


@pytest.mark.parametrize("kind", ["public", "symlink", "missing", "invalid"])
def test_unsafe_or_missing_credentials_fail_closed_without_exposing_value(tmp_path, kind):
    path = tmp_path / "credential"
    secret = "synthetic-secret-" + "a" * 40
    if kind != "missing":
        path.write_text(secret if kind != "invalid" else "bad\nvalue")
        path.chmod(0o644 if kind == "public" else 0o600)
    if kind == "symlink":
        link = tmp_path / "link"
        link.symlink_to(path)
        path = link
    with pytest.raises(PIFUnavailable) as failed:
        credential(filename=str(path))
    assert secret not in str(failed.value) and str(path) not in str(failed.value)


def test_dispatch_configuration_does_not_contain_rotating_token_values(tmp_path):
    template = {"api_version": "pif/pipeline/v2", "project_id": "knowledge.home", "processors": [{}]}
    values = dict(endpoint="https://pif.tailbdd92e.ts.net", token_file=str(tmp_path / "runner.token"),
                  paperless_token_env="SOURCE_TOKEN", project="knowledge.home", pipeline_template=template,
                  processor_release="knowledge.home-ai@1.1.0", model_revision="a" * 64,
                  submission_mode="ephemeral", template_sha256=hashlib.sha256(json.dumps(template, sort_keys=True).encode()).hexdigest())
    config = Binding(**values)
    assert config.token_env is None and config.model_dump()["token_file"] == values["token_file"]
    with pytest.raises(ValidationError):
        Binding(**values, token_env="CONFLICTING_ENV")
