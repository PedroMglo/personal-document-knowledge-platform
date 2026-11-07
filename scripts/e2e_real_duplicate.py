"""Real duplicate import and immutable-original verification. No private stdout."""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

import httpx


def cleanup_initial():
    root = Path("local/e2e_real")
    proof_path = root / "duplicate_test.private.json"
    proof = json.loads(proof_path.read_text())
    archived = root / "duplicate_initial.private.json"
    if not archived.exists():
        archived.write_bytes(proof_path.read_bytes())
        archived.chmod(0o600)
    imported = json.loads((root / "paperless_import.private.json").read_text())
    duplicate_id = proof["task"]["result_data"]["document_id"]
    assert duplicate_id not in {row["paperless_id"] for row in imported.values()}
    tokens = json.loads(Path("local/paperless.lab.json").read_text())
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        timeout=180,
        trust_env=False,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        response = client.get(f"/api/documents/{duplicate_id}/")
        response.raise_for_status()
        document = response.json()
        assert document["title"] == "Duplicate validation DOC-001"
        response = client.get(f"/api/documents/{duplicate_id}/download/", params={"original": "true"})
        response.raise_for_status()
        assert hashlib.sha256(response.content).hexdigest() == imported["DOC-001"]["sha256"]
        response = client.delete(f"/api/documents/{duplicate_id}/")
        response.raise_for_status()
        assert client.get(f"/api/documents/{imported['DOC-001']['paperless_id']}/").status_code == 200
    recovery = root / "duplicate_cleanup.private.json"
    recovery.write_text(
        json.dumps(
            {
                "test_created_duplicate_id": duplicate_id,
                "matching_original_sha256_verified": True,
                "removed_from_active_archive": True,
                "original_document_preserved": True,
            }
        )
    )
    recovery.chmod(0o600)
    print(json.dumps({"test_duplicate_removed": True, "original_document_preserved": True}), flush=True)


def main():
    os.umask(0o077)
    root = Path("local/e2e_real")
    manifest = json.loads((root / "document_inventory.private.json").read_text())
    credentials = json.loads(Path("local/paperless.lab.json").read_text())
    entry = manifest["documents"][0]
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        timeout=180,
        trust_env=False,
        headers={
            "Authorization": "Token " + credentials["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:
        before = client.get("/api/documents/?page_size=1").json()["count"]
        source = Path("/inputs") / entry["relative_path"]
        with source.open("rb") as stream:
            response = client.post(
                "/api/documents/post_document/",
                data={"title": "Duplicate validation " + entry["document_id"]},
                files={"document": (entry["document_id"] + ".pdf", stream, "application/pdf")},
            )
        response.raise_for_status()
        task_id = response.json()
        task = None
        for _ in range(180):
            response = client.get("/api/tasks/", params={"task_id": task_id})
            response.raise_for_status()
            rows = response.json()["results"]
            if rows and rows[0]["status"].lower() in {"success", "failure", "failed"}:
                task = rows[0]
                break
            time.sleep(1)
        if task is None:
            raise RuntimeError("Duplicate processing timeout")
        after = client.get("/api/documents/?page_size=1").json()["count"]
        originals = []
        for document in manifest["documents"]:
            path = Path("/inputs") / document["relative_path"]
            with path.open("rb") as stream:
                matches = hashlib.file_digest(stream, "sha256").hexdigest() == document["sha256"]
            originals.append(matches and path.stat().st_mtime_ns == document["original_mtime_ns"])
        proof = {
            "task_id": task_id,
            "task": task,
            "before": before,
            "after": after,
            "originals_unchanged": all(originals),
            "duplicate_rejected": task["status"].lower() in {"failure", "failed"} and before == after,
        }
        output = root / "duplicate_test.private.json"
        output.write_text(json.dumps(proof, indent=2))
        output.chmod(0o600)
        assert proof["duplicate_rejected"] and proof["originals_unchanged"]
        print(
            json.dumps(
                {
                    "duplicate_rejected": True,
                    "document_count_delta": after - before,
                    "originals_unchanged": True,
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    try:
        cleanup_initial() if sys.argv[1:] == ["--cleanup-initial"] else main()
    except Exception as exc:
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__}), flush=True)
        raise SystemExit(1)
