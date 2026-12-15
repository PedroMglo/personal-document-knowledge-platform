"""Native Paperless PNG import, Portuguese OCR, ACL and duplicate acceptance.

Only the previously generated synthetic table is read. No source document is
modified; the retained fixture has no knowledge approval or reader grants.
"""

import hashlib
import json
import os
import time

import httpx

from knowledge.airflow_backup_cycle import write_journal
from scripts.lab_env import ROOT
from scripts.qa_guard import require_legacy_archive_available

DIRECTORY = ROOT / "local/e2e_real"


def main():
    require_legacy_archive_available(ROOT)
    os.umask(0o077)
    original = (DIRECTORY / "vision_synthetic.png").read_bytes()
    digest = hashlib.sha256(original).hexdigest()
    title = "Acceptance synthetic image " + digest[:12]
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    with httpx.Client(
        base_url="http://127.0.0.1:18080",
        trust_env=False,
        timeout=90,
        headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"], "Accept": "application/json; version=10"},
    ) as client:
        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response

        def wait(task_id):
            for _ in range(180):
                tasks = request("GET", "/api/tasks/", params={"task_id": task_id}).json()["results"]
                if tasks and tasks[0]["status"] in {"success", "failure"}:
                    return tasks[0]
                time.sleep(1)
            raise RuntimeError("Synthetic image task deadline exceeded")

        def upload():
            return request(
                "POST",
                "/api/documents/post_document/",
                data={"title": title},
                files={"document": ("synthetic-portuguese.png", original, "image/png")},
            ).json()

        matches = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
        if not matches:
            task = wait(upload())
            write_journal(DIRECTORY / "image_import_task.private.json", task)
            assert task["status"] == "success"
            matches = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
        assert len(matches) == 1
        document = matches[0]
        identifier = document["id"]
        downloaded = request("GET", f"/api/documents/{identifier}/download/?original=true").content
        assert hashlib.sha256(downloaded).hexdigest() == digest
        users = request("GET", "/api/users/?page_size=100").json()["results"]
        owner = next(row["id"] for row in users if row["username"] == "labadmin")
        tags = {row["name"]: row["id"] for row in request("GET", "/api/tags/?page_size=100").json()["results"]}
        document = request(
            "PATCH",
            f"/api/documents/{identifier}/",
            json={
                "owner": owner,
                "tags": [tags["Rever/Indexacao"]],
                "set_permissions": {"view": {"users": [], "groups": []}, "change": {"users": [], "groups": []}},
            },
        ).json()
        text = document["content"]
        assert "SYN-VLM-42" in text and "SYN-VLM-11" in text
        assert "ENERG" in text.upper() and "COZINHA" in text.upper()
        archive = request("GET", f"/api/documents/{identifier}/download/?original=false")
        assert archive.headers["content-type"].startswith("application/pdf") and archive.content.startswith(b"%PDF-")
        denied = client.get(
            f"/api/documents/{identifier}/", headers={"Authorization": "Token " + tokens["PAPERLESS_READER_TOKEN"]}
        )
        assert denied.status_code in {403, 404}
        before = request("GET", "/api/documents/").json()["count"]
        duplicate = wait(upload())
        write_journal(DIRECTORY / "image_duplicate_task.private.json", duplicate)
        assert duplicate["status"] == "failure" and "duplicate" in json.dumps(duplicate).casefold()
        assert request("GET", "/api/documents/").json()["count"] == before
    result = {
        "png_import": True,
        "synthetic_only": True,
        "original_sha256_matches": True,
        "portuguese_ocr_searchable": True,
        "ocr_characters": len(text),
        "archive_pdf_created": True,
        "unauthorized_reader_denied": True,
        "duplicate_rejected_no_new_document": True,
        "fixture_retained_unapproved": True,
    }
    write_journal(DIRECTORY / "image_import.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_journal(DIRECTORY / "image_import_error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1)
