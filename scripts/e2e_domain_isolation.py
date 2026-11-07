"""Real PIF/SQL proof: a broken domain must not starve a healthy cached domain."""

import hashlib
import json
import os

from knowledge.config import Domain, Registry
from knowledge.db import connection
from knowledge.paperless import Paperless, eligible
from knowledge.pif_sync import Bindings, PIFReconciliationFailed, reconcile_pif
from scripts.e2e_pif_prepare import save
from scripts.e2e_source050_restore import table_fingerprints
from scripts.lab_env import ROOT, configure


def main():
    configure()
    os.umask(0o077)
    root = ROOT / "local/e2e_real/source050"
    state = json.loads((root / "state.private.json").read_text())
    os.environ.update(state["environment"])
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    os.environ["KNOWLEDGE_PIF_BINDINGS_FILE"] = str(root / "bindings.private.json")
    binding = Bindings.load().domains[domain.id]
    os.environ[binding.token_env] = state["pif_token"]
    with connection(domain.dsn()) as conn:
        known = {row["paperless_id"]: row for row in conn.execute("SELECT * FROM documents.sources")}
    source = Paperless(os.environ[registry.paperless_api_env], os.environ[binding.paperless_token_env])
    try:
        tags, documents = source.tags(), {}
        for row in source.objects("documents"):
            document = source.get_document(row["id"], tags)
            if document and eligible(document, domain):
                documents[document.id] = document
    finally:
        source.close()
    fingerprint = {
        "domain": domain.model_dump(),
        "binding": binding.model_dump(),
        "sources": [
            [d.id, d.fingerprint, d.metadata_revision, str(known.get(d.id, {}).get("reindex_nonce"))]
            for d in sorted(documents.values(), key=lambda document: document.id)
        ],
    }
    snapshot = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
    with connection(os.environ[registry.control_dsn_env]) as conn:
        latest = conn.execute(
            "SELECT * FROM pif_dispatches WHERE domain_id=%s ORDER BY created_at DESC,idempotency_key DESC LIMIT 1",
            (domain.id,),
        ).fetchone()
    if not latest or latest["snapshot_fingerprint"] != snapshot or latest["state"] != "active":
        raise RuntimeError("Refuse to submit a new dispatch in this read-mostly regression test")
    before = table_fingerprints(domain.database)
    broken = Domain.model_validate(
        {**domain.model_dump(), "id": "synthetic_missing_binding", "database": "synthetic_missing_binding"}
    )
    registry = registry.model_copy(update={"domains": [broken, domain]})
    try:
        reconcile_pif(registry)
    except PIFReconciliationFailed as exc:
        assert exc.summary["domain_results"][broken.id]["state"] == "failed"
        assert exc.summary["domain_results"][domain.id]["state"] == "completed"
        assert table_fingerprints(domain.database) == before
        result = {
            "status": "PASS",
            "failed_domain_did_not_block_healthy_domain": True,
            "healthy_domain_sql_unchanged": True,
            "real_pif_api": True,
            "real_postgresql": True,
            "new_inference_executed": False,
            "nonzero_failure_preserved": True,
        }
        save(ROOT / "local/e2e_real/domain-isolation.private.json", result)
        print(json.dumps(result))
    else:
        raise RuntimeError("Expected aggregate failure after reconciling healthy domain")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(
            ROOT / "local/e2e_real/domain-isolation-error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
