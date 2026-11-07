"""Bind the approved production templates to owner-issued rotating credentials.

Requires the affected central pilot and its real REST/MCP checks to pass first.
No token issuance, PIF registry write, DDL or recurring service activation here.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path

from knowledge.config import Registry
from knowledge.pif_sync import Bindings, credential
from scripts.daily_production_backup import durable_json
from scripts.lab_env import ROOT
from scripts.prepare_pif_central_pilot import DIRECTORY as PILOT
from scripts.production_databases import DIRECTORY


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--credentials-directory", type=Path, required=True)
    parser.add_argument("--home-runner", required=True)
    parser.add_argument("--home-verifier", required=True)
    parser.add_argument("--personal-runner", required=True)
    parser.add_argument("--personal-verifier", required=True)
    parser.add_argument("--endpoint", default="https://pif.tailbdd92e.ts.net")
    args = parser.parse_args()
    for name in ["home.result.private.json", "personal.result.private.json", "clients.private.json"]:
        assert json.loads((PILOT / name).read_text())["status"] == "PASS", "Finish the affected central pilot first"
    credentials_directory = args.credentials_directory
    assert credentials_directory.is_absolute() and credentials_directory.is_dir() and not credentials_directory.is_symlink()
    assert credentials_directory.stat().st_mode & 0o077 == 0
    registry = Registry.load(DIRECTORY / "domains.yaml")
    assert {domain.id for domain in registry.domains if domain.enabled} == {"home", "personal"}
    manifest = json.loads((ROOT / "contracts/pif-onboarding-v2/manifest.json").read_text())
    sync = json.loads((DIRECTORY / "sync.runtime.json").read_text())
    domains = {}
    seen = set()
    for domain in registry.domains:
        reviewed = manifest["domains"][domain.id]
        template_path = ROOT / "contracts/pif-onboarding-v2" / (domain.id + ".pipeline.json")
        assert hashlib.sha256(template_path.read_bytes()).hexdigest() == manifest["files"][template_path.name]
        template = json.loads(template_path.read_text())
        refs = {}
        for kind in ["runner", "verifier"]:
            relative = Path(getattr(args, domain.id + "_" + kind))
            assert not relative.is_absolute() and ".." not in relative.parts and relative.parts
            host = credentials_directory / relative
            assert host.resolve().is_relative_to(credentials_directory.resolve())
            token = credential(filename=str(host))
            assert token and token not in seen, "Use four separate owner-issued identities"
            seen.add(token)
            refs[kind] = str(Path("/run/pif-credentials") / relative)
        assert sync.get(registry.sync_token_env), "Keep the existing minimum Paperless source account"
        domains[domain.id] = {
            "endpoint": args.endpoint, "project": reviewed["project"], "token_file": refs["runner"],
            "verification_token_file": refs["verifier"], "paperless_token_env": registry.sync_token_env,
            "pipeline_template": template, "submission_mode": "ephemeral", "ttl_seconds": 86400,
            "template_sha256": hashlib.sha256(json.dumps(template, sort_keys=True).encode()).hexdigest(),
            "processor_release": "knowledge." + ("home" if domain.adapter == "home" else "document") + "-ai@1.1.0",
            "model_revision": domain.answer_model.revision, "audit_transport": "run-snapshot-v1",
        }
    binding = Bindings.model_validate({"version": 1, "domains": domains})
    target = DIRECTORY / "pif-bindings.json"
    assert not target.exists(), "Review an existing production binding rather than silently replace it"
    env = DIRECTORY / "paperless.compose.private.env"
    assert "PDKP_PIF_CREDENTIALS_DIRECTORY=" not in env.read_text()
    before = DIRECTORY / "pif-activation-before"
    before.mkdir(mode=0o700)
    for name in ["sync.runtime.json", "paperless.compose.private.env"]:
        (before / name).write_bytes((DIRECTORY / name).read_bytes())
    durable_json(target, binding.model_dump(exclude_none=True))
    sync["KNOWLEDGE_PIF_BINDINGS_FILE"] = "/run/config/pif-bindings.json"
    durable_json(DIRECTORY / "sync.runtime.json", sync)
    with env.open("a") as stream:
        stream.write("PDKP_PIF_CREDENTIALS_DIRECTORY=" + str(credentials_directory) + "\n")
    result = {"status": "PREPARED_NOT_STARTED", "domains": len(domains), "distinct_identities": len(seen),
              "sdk": "0.3.4", "audit_transport": "run-snapshot-v1", "submission_mode": "ephemeral",
              "pif_tokens_embedded": False, "credential_directory_bind": True,
              "source_acl_or_classification_changed": False}
    durable_json(DIRECTORY / "pif-binding-preparation.private.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
