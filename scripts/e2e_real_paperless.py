"""Private-document import through the native API; stdout contains counts only.

Read-only original mount must be /inputs. Never prints names, OCR or API bodies.
All imports start owner-only, with both restricted and review tags, and no approval.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import httpx

ROOT = Path("local/e2e_real")
BASE = "http://127.0.0.1:18080"


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    path.chmod(0o600)


def pages(path, output):
    result = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, check=False
    )
    if result.returncode:
        raise RuntimeError("Local PDF extraction failed")
    raw = result.stdout.decode("utf-8")
    parts = raw.split("\f")
    if not parts[-1].strip():
        parts.pop()
    save(output, [{"physical_page": i + 1, "text": text} for i, text in enumerate(parts)])
    return {
        "pages": len(parts),
        "characters": sum(len(x.strip()) for x in parts),
        "pages_under_100_characters": sum(len(x.strip()) < 100 for x in parts),
    }


def run():
    os.umask(0o077)
    manifest = json.loads((ROOT / "document_inventory.private.json").read_text())
    tokens = json.loads(Path("local/paperless.lab.json").read_text())
    state_path = ROOT / "paperless_import.private.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    with httpx.Client(
        base_url=BASE,
        timeout=180,
        trust_env=False,
        follow_redirects=False,
        headers={
            "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
            "Accept": "application/json; version=10",
        },
    ) as client:

        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            if response.status_code >= 300:
                raise RuntimeError(f"Paperless HTTP {response.status_code}")
            return response

        def objects(kind):
            rows = []
            for page in range(1, 101):
                data = request("GET", f"/api/{kind}/", params={"page_size": 100, "page": page}).json()
                if isinstance(data, list):
                    if page != 1:
                        raise RuntimeError("Unexpected list pagination")
                    return data
                rows.extend(data["results"])
                if not data.get("next"):
                    return rows
            raise RuntimeError("Pagination exceeded")

        admin = next(u for u in objects("users") if u["username"] == "labadmin")
        admin_id = admin["id"]
        for workflow in objects("workflows"):
            if workflow.get("enabled"):
                for action in workflow.get("actions", []):
                    if action.get("assign_owner") not in (None, admin_id):
                        raise RuntimeError("Incoming workflow owner policy needs review")
                    if any(
                        action.get(k)
                        for k in (
                            "assign_view_users",
                            "assign_view_groups",
                            "assign_change_users",
                            "assign_change_groups",
                        )
                    ):
                        raise RuntimeError("Incoming workflow permission grant needs review")
        for config in objects("config"):
            if config.get("ai_enabled") is not False:
                raise RuntimeError("Paperless native AI must be disabled")
        tags = {t["name"]: t["id"] for t in objects("tags")}
        required = [tags["Rever/Indexacao"], tags["Sensivel/Restrito"]]
        existing = objects("documents")
        for entry in manifest["documents"]:
            key = entry["document_id"]
            original = Path("/inputs") / entry["relative_path"]
            assert hashlib.file_digest(original.open("rb"), "sha256").hexdigest() == entry["sha256"]
            assert (
                original.stat().st_size == entry["size_bytes"]
                and original.stat().st_mtime_ns == entry["original_mtime_ns"]
            )
            native = pages(original, ROOT / f"{key}.original_pages.private.json")
            item = state.setdefault(key, {"sha256": entry["sha256"], "native_text": native})
            title = "Private validation " + key
            found = next((d for d in existing if d["title"] == title), None)
            if not item.get("task_id") and not item.get("paperless_id") and not found:
                with original.open("rb") as stream:
                    response = request(
                        "POST",
                        "/api/documents/post_document/",
                        data={"title": title, "tags": required},
                        files={"document": (key + ".pdf", stream, "application/pdf")},
                    )
                item["task_id"] = response.json()
                item["upload_accepted"] = True
                save(state_path, state)
            if found:
                item["paperless_id"] = found["id"]
            print(
                json.dumps(
                    {
                        "document": key,
                        "submitted": bool(item.get("task_id") or item.get("paperless_id")),
                        "native_text": native,
                    }
                ),
                flush=True,
            )
        started = time.monotonic()
        while any(not item.get("paperless_id") for item in state.values()):
            for key, item in state.items():
                if item.get("paperless_id"):
                    continue
                data = request("GET", "/api/tasks/", params={"task_id": item["task_id"]}).json()
                rows = data.get("results", []) if isinstance(data, dict) else data
                if not rows:
                    continue
                task = rows[0]
                status = task.get("status", "").lower()
                item["status"] = status
                if status in {"failure", "failed", "revoked"}:
                    save(ROOT / f"{key}.task_failure.private.json", task)
                    save(state_path, state)
                    raise RuntimeError("Paperless task failed; evidence saved privately")
                if status == "success":
                    matches = request(
                        "GET", "/api/documents/", params={"title__iexact": "Private validation " + key}
                    ).json()["results"]
                    if len(matches) != 1:
                        raise RuntimeError("Ambiguous imported document identity")
                    item["paperless_id"] = matches[0]["id"]
                    save(state_path, state)
                    print(
                        json.dumps(
                            {
                                "document": key,
                                "ocr_task": "success",
                                "elapsed_seconds": round(time.monotonic() - started, 1),
                            }
                        ),
                        flush=True,
                    )
            if time.monotonic() - started > 3600:
                raise RuntimeError("OCR timeout; do not resubmit without reconciliation")
            time.sleep(5)
        for entry in manifest["documents"]:
            key = entry["document_id"]
            item = state[key]
            doc_id = item["paperless_id"]
            document = request(
                "PATCH",
                f"/api/documents/{doc_id}/",
                json={
                    "owner": admin_id,
                    "tags": required,
                    "set_permissions": {
                        "view": {"users": [], "groups": []},
                        "change": {"users": [], "groups": []},
                    },
                },
            ).json()
            assert document["owner"] == admin_id and tags["Indexacao/Aprovada"] not in document["tags"]
            original = request(
                "GET", f"/api/documents/{doc_id}/download/", params={"original": "true"}
            ).content
            assert hashlib.sha256(original).hexdigest() == entry["sha256"]
            archive = request(
                "GET", f"/api/documents/{doc_id}/download/", params={"original": "false"}
            ).content
            archive_path = ROOT / f"{key}.archive.private.pdf"
            archive_path.write_bytes(archive)
            archive_path.chmod(0o600)
            mapped = pages(archive_path, ROOT / f"{key}.paperless_pages.private.json")
            assert mapped["pages"] == int(entry["pages"])
            save(ROOT / f"{key}.paperless_document.private.json", document)
            acl = {}
            for name in ["PAPERLESS_SYNC_TOKEN", "PAPERLESS_READER_TOKEN", "PAPERLESS_OUTSIDER_TOKEN"]:
                response = client.get(
                    f"/api/documents/{doc_id}/", headers={"Authorization": "Token " + tokens[name]}
                )
                acl[name] = response.status_code
                assert response.status_code in (403, 404)
            item.update(
                {
                    "original_sha256_verified": True,
                    "archive_pages": mapped,
                    "ocr_content_characters": len(document["content"]),
                    "ocr_content_formfeeds": document["content"].count("\f"),
                    "owner_only": True,
                    "denied_statuses": acl,
                    "original_unchanged": True,
                }
            )
            save(state_path, state)
            print(
                json.dumps(
                    {
                        "document": key,
                        "processed": True,
                        "pages": mapped["pages"],
                        "ocr_characters": len(document["content"]),
                        "low_text_pages": mapped["pages_under_100_characters"],
                        "original_preserved": True,
                        "owner_only": True,
                    }
                ),
                flush=True,
            )
    return state


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:
        import traceback

        save(
            ROOT / "paperless_error.private.json",
            {"error_type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps(
                {
                    "status": "FAILED",
                    "error_type": type(exc).__name__,
                    "private_evidence": "paperless_error.private.json",
                }
            ),
            flush=True,
        )
        raise SystemExit(1)
