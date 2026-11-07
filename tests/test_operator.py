import json
import os
import sys

import httpx
import pytest
from pydantic import ValidationError

from knowledge import operator


def profile(**changes):
    return operator.Profile.model_validate(
        {
            "description": "Synthetic read-only client",
            "purpose": "validation",
            "api_base": "http://127.0.0.1:18081",
            "paperless_url": "http://127.0.0.1:18080",
            "default_domain": "sample",
            "token_env": "PDKP_SYNTHETIC_TOKEN",
            **changes,
        }
    )


def test_portal_token_refuses_noninteractive_output_before_reading_secret(monkeypatch, capsys):
    monkeypatch.setattr(operator.sys.stdout, "isatty", lambda: False)

    def must_not_read(_):
        pytest.fail("Do not read a credential for redirected output")

    monkeypatch.setattr(operator, "token_for", must_not_read)
    with pytest.raises(operator.OperatorError, match="terminal interativo"):
        operator.portal_token(profile())
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com",
        "http://192.0.2.1",
        "http://localhost:18081",
        "http://user:secret@127.0.0.1",
        "http://127.0.0.1?redirect=cloud",
        "http://127.0.0.1#secret",
        "https://*.ts.net",
        "https://.ts.net",
        "http://node.tailnet.ts.net",
        "http://127.0.0.1:99999",
    ],
)
def test_client_rejects_unreviewed_transports(url):
    with pytest.raises(ValidationError):
        profile(api_base=url)


def test_client_requires_one_credential_source_and_existing_default():
    assert profile(api_base="https://synthetic.example.ts.net").api_base.startswith("https://")
    for values in [
        {"token_env": None},
        {"token_file": "private.json", "token_key": "reader"},
        {"token_env": None, "token_file": "private.json"},
    ]:
        with pytest.raises(ValidationError):
            profile(**values)
    with pytest.raises(ValidationError):
        operator.Profiles(default_profile="missing", profiles={"sample": profile()})


def test_credentials_reject_readable_files_symlinks_and_invalid_bearer(tmp_path, monkeypatch):
    secret = tmp_path / "private.json"
    secret.write_text(json.dumps({"reader": "x" * 32}))
    secret.chmod(0o644)
    with pytest.raises(operator.OperatorError):
        operator.private_json(secret)
    secret.chmod(0o600)
    linked = tmp_path / "link.json"
    linked.symlink_to(secret)
    with pytest.raises(operator.OperatorError):
        operator.private_json(linked)
    assert operator.token_for(profile(token_env=None, token_file=str(secret), token_key="reader")) == "x" * 32
    monkeypatch.setenv("PDKP_SYNTHETIC_TOKEN", "x" * 32 + "\n")
    with pytest.raises(operator.OperatorError):
        operator.token_for(profile())


def test_authentication_never_follows_redirect_or_exposes_response(monkeypatch):
    token = "synthetic-never-print-" + "x" * 32
    monkeypatch.setenv("PDKP_SYNTHETIC_TOKEN", token)
    client = httpx.Client
    seen = []

    def respond(request):
        seen.append(request)
        assert request.headers["authorization"] == "Bearer " + token
        return httpx.Response(302, headers={"Location": "https://example.com"}, text=token)

    def isolated_client(**kwargs):
        assert kwargs["trust_env"] is False and kwargs["follow_redirects"] is False
        return client(**kwargs, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(operator.httpx, "Client", isolated_client)
    with pytest.raises(operator.OperatorError) as failure:
        operator.request(profile(), "GET", "/v1/domains")
    assert len(seen) == 1 and token not in str(failure.value)


def test_mcp_wrapper_hides_secret_and_does_not_forward_writer_environment(tmp_path, monkeypatch, capsys):
    configuration = tmp_path / "profiles.json"
    configuration.write_text(
        operator.Profiles(default_profile="sample", profiles={"sample": profile()}).model_dump_json()
    )
    configuration.chmod(0o600)
    secret = "synthetic-secret-" + "x" * 32
    monkeypatch.setenv("PDKP_SYNTHETIC_TOKEN", secret)
    monkeypatch.setenv("PIF_DATABASE_PASSWORD", "must-not-be-forwarded")
    arguments = ["knowledge-client", "--profiles", str(configuration), "mcp-config"]
    monkeypatch.setattr(sys, "argv", arguments)
    old_umask = os.umask(0o077)
    try:
        operator.main()
        config_text = capsys.readouterr().out
        config = json.loads(config_text)["mcpServers"]["knowledge-sample"]
        assert secret not in config_text and config["args"][-1] == "mcp-stdio"
        monkeypatch.setattr(sys, "argv", arguments[:-1] + ["mcp-stdio"])
        captured = {}

        class Executed(Exception):
            pass

        def execute(path, argv, environment):
            captured.update(path=path, args=argv, env=environment)
            raise Executed

        monkeypatch.setattr(operator.os, "execve", execute)
        with pytest.raises(Executed):
            operator.main()
        assert captured["env"]["KNOWLEDGE_API_TOKEN"] == secret
        assert "PIF_DATABASE_PASSWORD" not in captured["env"]
        assert secret not in json.dumps(captured["args"])
    finally:
        os.umask(old_umask)


def test_initialization_preserves_existing_preferences_and_writes_no_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(operator, "ROOT", tmp_path)
    folder = tmp_path / "local"
    folder.mkdir()
    secret = "synthetic-secret-" + "x" * 32
    (folder / "credentials.lab.json").write_text(json.dumps({"home-reader": secret}))
    destination = folder / "operator/profiles.json"
    result = operator.initialize_current(destination)
    assert result["services_changed"] is False and secret not in destination.read_text()
    assert destination.stat().st_mode & 0o777 == 0o600
    before = destination.read_bytes()
    with pytest.raises(operator.OperatorError):
        operator.initialize_current(destination)
    assert destination.read_bytes() == before
