"""Native Paperless import of synthetic UTF-8 text, email and TIFF fixtures.

Tests archive functionality separately from PIF/AI support. Originals generated
here are retained, owner-only and unapproved for knowledge indexing.
"""

import argparse
import hashlib
import io
import json
import os
import time
from email.message import EmailMessage

import httpx
from PIL import Image

from knowledge.airflow_backup_cycle import write_journal
from scripts.lab_env import ROOT
from scripts.qa_guard import require_legacy_archive_available

DIRECTORY = ROOT / "local/e2e_real/format-import"


def main():
    require_legacy_archive_available(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("--formats", nargs="+", choices=["txt", "eml", "tiff"], default=["txt", "eml", "tiff"])
    options = parser.parse_args()
    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    message = EmailMessage()
    message["From"] = "fixture@example.invalid"
    message["To"] = "archive@example.invalid"
    message["Subject"] = "Acceptance synthetic email format"
    message["Date"] = "Sun, 01 Nov 2026 12:00:00 +0000"
    message["Message-ID"] = "<knowledge-format-fixture-v1@example.invalid>"
    message.set_content("Documento sintético em português. Referência SYN-EMAIL-42.\nConservação e manutenção de um telescópio de teste.")
    with Image.open(ROOT / "local/e2e_real/vision_synthetic.png") as image:
        stream = io.BytesIO()
        image.convert("RGB").save(stream, format="TIFF", compression="tiff_lzw", dpi=(300, 300))
        tiff = stream.getvalue()
    fixtures = [
        ("txt", "text/plain", "Documento sintético em português. Referência SYN-TEXT-42.\nManutenção de um telescópio de teste.\n".encode(), "SYN-TEXT-42"),
        ("eml", "message/rfc822", message.as_bytes(), "SYN-EMAIL-42"),
        ("tiff", "image/tiff", tiff, "SYN-VLM-42"),
    ]
    previous = DIRECTORY / "result.json"
    results = json.loads(previous.read_text())["formats"] if previous.exists() else {}
    with httpx.Client(base_url="http://127.0.0.1:18080", trust_env=False, timeout=90,
                      headers={"Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
                               "Accept": "application/json; version=10"}) as client:
        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            response.raise_for_status()
            return response

        users = request("GET", "/api/users/?page_size=100").json()["results"]
        owner = next(row["id"] for row in users if row["username"] == "labadmin")
        tags = {row["name"]: row["id"] for row in request("GET", "/api/tags/?page_size=100").json()["results"]}
        for extension, mime, body, marker in fixtures:
            if extension not in options.formats:
                continue
            digest = hashlib.sha256(body).hexdigest()
            title = "Acceptance synthetic format " + extension + " " + digest[:12]
            path = DIRECTORY / (extension + "." + digest[:12] + ".original.private." + extension)
            if path.exists():
                assert path.read_bytes() == body
            else:
                path.write_bytes(body)
                path.chmod(0o600)
            matches = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
            if not matches:
                response = client.post("/api/documents/post_document/", data={"title": title},
                                       files={"document": ("synthetic." + extension, body, mime)})
                if response.status_code != 200:
                    write_journal(DIRECTORY / (extension + ".upload.private.json"), {"status": response.status_code, "body": response.text})
                    results[extension] = {"status": "FAIL", "stage": "upload", "http_status": response.status_code}
                    continue
                task_id = response.json()
                deadline = time.monotonic() + 180
                while True:
                    tasks = request("GET", "/api/tasks/", params={"task_id": task_id}).json()["results"]
                    if tasks and tasks[0]["status"] in {"success", "failure"}:
                        task = tasks[0]
                        break
                    if time.monotonic() > deadline:
                        raise RuntimeError("Synthetic format task deadline exceeded")
                    time.sleep(1)
                write_journal(DIRECTORY / (extension + ".task.private.json"), task)
                if task["status"] != "success":
                    error = str(task.get("result_data", {}).get("error_message", ""))
                    converter_unavailable = extension == "eml" and "converting email to PDF" in error and "Connection refused" in error
                    results[extension] = {"status": "BLOCKED" if converter_unavailable else "FAIL",
                                          "stage": "asynchronous_processing",
                                          "reason": "local_email_converter_unavailable" if converter_unavailable else "processing_failure"}
                    continue
                matches = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
            assert len(matches) == 1
            identifier = matches[0]["id"]
            document = request("PATCH", f"/api/documents/{identifier}/", json={
                "owner": owner, "tags": [tags["Rever/Indexacao"]],
                "set_permissions": {"view": {"users": [], "groups": []}, "change": {"users": [], "groups": []}},
            }).json()
            assert marker in document["content"]
            original = request("GET", f"/api/documents/{identifier}/download/?original=true").content
            assert hashlib.sha256(original).hexdigest() == digest
            denied = client.get(f"/api/documents/{identifier}/", headers={
                "Authorization": "Token " + tokens["PAPERLESS_READER_TOKEN"]})
            assert denied.status_code in {403, 404}
            archive = client.get(f"/api/documents/{identifier}/download/?original=false")
            archive_pdf = archive.status_code == 200 and archive.content.startswith(b"%PDF-")
            results[extension] = {"status": "PASS", "paperless_id": identifier, "sha256": digest,
                                  "bytes": len(body), "content_characters": len(document["content"]),
                                  "original_hash_matches": True, "searchable_text": True,
                                  "pdf_archive_available": archive_pdf, "reader_denied": True,
                                  "retained_unapproved": True, "pif_ai_processing_tested": False}
            write_journal(DIRECTORY / "result.json", {"synthetic_only": True, "formats": results})
    write_journal(DIRECTORY / "result.json", {"synthetic_only": True, "formats": results})
    print(json.dumps({"synthetic_only": True, "formats": results}), flush=True)
    assert all(results[name]["status"] == "PASS" for name in options.formats)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        DIRECTORY.mkdir(mode=0o700, exist_ok=True)
        write_journal(DIRECTORY / "error.private.json", {"type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAILED", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        raise SystemExit(1)
