"""Real Office/EML ingestion on the isolated restored Paperless, never production.

Creates only synthetic fixtures. Local Tika/Gotenberg must already be running.
Checks asynchronous tasks, original SHA-256, searchable text, archive PDF/pages,
owner-only access and exact duplicate rejection. This is not a claim of AI use.
"""

import hashlib
import io
import json
import os
import time
from email.message import EmailMessage
from uuid import uuid4

import httpx

from knowledge.airflow_backup_cycle import write_journal
from scripts.lab_env import ROOT

DIRECTORY = ROOT / "local/e2e_real/office-v4"
BASE = "http://127.0.0.1:18090"
MIMES = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text",
    "eml": "message/rfc822",
}


def generate(kind, path, marker):
    if kind == "docx":
        from docx import Document

        document = Document()
        document.core_properties.author = "PDKP synthetic QA"
        document.add_heading(marker, 0)
        document.add_paragraph("Manual sintético de uma bicicleta. Conservação: guardar em local seco.")
        document.add_paragraph("Texto português para validar a conversão local, sem dados pessoais.")
        document.save(path)
    elif kind == "xlsx":
        from openpyxl import Workbook
        from openpyxl.styles import Alignment

        workbook = Workbook()
        workbook.properties.creator = "PDKP synthetic QA"
        sheet = workbook.active
        sheet.title = "Inventario"
        for row in [
            [marker, ""],
            ["Equipamento", "Telescópio de ensaio"],
            ["Estado", "Documentado, sem confirmação física"],
        ]:
            sheet.append(row)
        sheet.column_dimensions["A"].width = 42
        sheet.column_dimensions["B"].width = 48
        for row in sheet:
            for cell in row:
                cell.alignment = Alignment(wrap_text=True)
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
        sheet.page_setup.fitToWidth = sheet.page_setup.fitToHeight = 1
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.print_area = "A1:B3"
        workbook.save(path)
    elif kind == "pptx":
        from pptx import Presentation
        from pptx.util import Pt

        presentation = Presentation()
        presentation.core_properties.author = "PDKP synthetic QA"
        slide = presentation.slides.add_slide(presentation.slide_layouts[1])
        slide.shapes.title.text = marker
        slide.shapes.title.text_frame.paragraphs[0].font.size = Pt(28)
        slide.placeholders[
            1
        ].text = "Projeto científico sintético.\nPlaneamento e observação astronómica.\nSem dados pessoais."
        presentation.save(path)
    elif kind == "odt":
        from odf.opendocument import OpenDocumentText
        from odf.text import P

        document = OpenDocumentText()
        document.text.addElement(P(text=marker))
        document.text.addElement(
            P(text="Garantia sintética de equipamento fotográfico. Conservar a documentação.")
        )
        document.save(str(path), addsuffix=False)
    else:
        message = EmailMessage()
        message["From"] = "fixture@example.invalid"
        message["To"] = "reader@example.invalid"
        message["Subject"] = marker
        message["Date"] = "Mon, 02 Nov 2026 12:00:00 +0000"
        message.set_content(marker + "\nMensagem sintética em português. Agendar a revisão da bicicleta.\n")
        path.write_bytes(message.as_bytes())
    path.chmod(0o600)


def main():
    from pypdf import PdfReader

    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700, exist_ok=True)
    state_path = DIRECTORY / "state.private.json"
    state = (
        json.loads(state_path.read_text())
        if state_path.exists()
        else {"suffix": uuid4().hex[:8], "documents": {}}
    )
    write_journal(state_path, state)
    tokens = json.loads(
        (ROOT / "local/e2e_real/restore_drill_v4/verified/configuration/paperless.lab.json").read_text()
    )
    headers = {
        "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
        "Accept": "application/json; version=10",
    }
    results = {}
    with httpx.Client(
        base_url=BASE, headers=headers, trust_env=False, follow_redirects=False, timeout=120
    ) as client:

        def request(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            if response.status_code >= 300:
                raise RuntimeError("Restored Paperless rejected an Office validation request")
            return response

        def task(identifier):
            deadline = time.monotonic() + 300
            while time.monotonic() < deadline:
                data = request("GET", "/api/tasks/", params={"task_id": identifier}).json()
                entries = data["results"] if isinstance(data, dict) else data
                if entries and entries[0]["status"] in {"success", "failure"}:
                    return entries[0]
                time.sleep(1)
            write_journal(DIRECTORY / "timed-out-task.private.json", {"task_id": identifier, "last_response": data})
            raise RuntimeError("Local conversion task timed out")

        for kind, mime in MIMES.items():
            marker = "SYN-V4-" + kind.upper() + "-" + state["suffix"]
            path = DIRECTORY / ("synthetic." + kind)
            if not path.exists():
                generate(kind, path, marker)
            body = path.read_bytes()
            title = "Office validation " + kind + " " + state["suffix"]
            rows = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
            if not rows:
                identifier = request(
                    "POST",
                    "/api/documents/post_document/",
                    data={"title": title},
                    files={"document": (path.name, body, mime)},
                ).json()
                state.setdefault("task_attempts", {}).setdefault(kind, []).append(identifier)
                write_journal(state_path, state)
                outcome = task(identifier)
                write_journal(DIRECTORY / (kind + ".task.private.json"), outcome)
                if outcome["status"] != "success":
                    results[kind] = {"status": "FAIL", "stage": "local_conversion"}
                    write_journal(DIRECTORY / "result.private.json", results)
                    continue
                rows = request("GET", "/api/documents/", params={"title__iexact": title}).json()["results"]
            assert len(rows) == 1
            row = request("GET", f"/api/documents/{rows[0]['id']}/", params={"full_perms": "true"}).json()
            assert marker in row["content"] and row["owner"] is not None
            original = request(
                "GET", f"/api/documents/{row['id']}/download/", params={"original": "true"}
            ).content
            assert hashlib.sha256(original).digest() == hashlib.sha256(body).digest()
            archive = request(
                "GET", f"/api/documents/{row['id']}/download/", params={"original": "false"}
            ).content
            assert archive.startswith(b"%PDF")
            pages = len(PdfReader(io.BytesIO(archive)).pages)
            assert pages >= 1
            archive_path = DIRECTORY / (kind + ".archive.private.pdf")
            archive_path.write_bytes(archive)
            archive_path.chmod(0o600)
            denied = client.get(
                f"/api/documents/{row['id']}/",
                headers={"Authorization": "Token " + tokens["PAPERLESS_READER_TOKEN"]},
            )
            assert denied.status_code in {403, 404}
            state["documents"][kind] = row["id"]
            write_journal(state_path, state)
            results[kind] = {
                "status": "PASS",
                "original_sha256": True,
                "searchable_text": True,
                "archive_pdf": True,
                "pages": pages,
                "owner_present": True,
                "ungranted_reader_denied": True,
            }
            write_journal(DIRECTORY / "result.private.json", results)
            print(json.dumps({"format": kind, "status": "PASS", "pages": pages}), flush=True)
        if results.get("docx", {}).get("status") == "PASS":
            before = request("GET", "/api/documents/", params={"page_size": 1}).json()["count"]
            path = DIRECTORY / "synthetic.docx"
            identifier = request(
                "POST",
                "/api/documents/post_document/",
                data={"title": "Duplicate synthetic validation"},
                files={"document": (path.name, path.read_bytes(), MIMES["docx"])},
            ).json()
            outcome = task(identifier)
            write_journal(DIRECTORY / "duplicate.task.private.json", outcome)
            after = request("GET", "/api/documents/", params={"page_size": 1}).json()["count"]
            assert outcome["status"] == "failure" and before == after
            results["exact_duplicate"] = {"rejected": True, "document_count_unchanged": True}
    results["status"] = "PASS" if all(results[k]["status"] == "PASS" for k in MIMES) else "FAIL"
    results["inference_executed"] = False
    results["production_archive_modified"] = False
    write_journal(DIRECTORY / "result.private.json", results)
    print(
        json.dumps({"status": results["status"], "formats": len(MIMES), "inference_executed": False}),
        flush=True,
    )
    if results["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_journal(
            DIRECTORY / "error.private.json",
            {"type": type(exc).__name__, "traceback": traceback.format_exc()},
        )
        print(
            json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True
        )
        raise SystemExit(1) from None
