"""One bounded native version case on the existing restored QA archive only.

Never uses production, changes sharing, runs PIF/AI or purges the trash. Durable
task IDs prevent an operator rerun from submitting the same upload again.
"""

import hashlib
import io
import json
import os
import subprocess
import time
from contextlib import closing
from uuid import uuid4

import httpx
from reportlab.pdfgen import canvas

from knowledge.paperless import Paperless
from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT
from scripts.prepare_pif_central_pilot import BASE
from scripts.prepare_pif_central_pilot import STATE as PILOT_STATE

DIRECTORY = ROOT / "local/development/paperless-version-case"
STATE = DIRECTORY / "state.private.json"


def fixture(marker, revision):
    output = io.BytesIO()
    pdf = canvas.Canvas(output, pagesize=(595, 842), invariant=1)
    pdf.setTitle(f"Synthetic version metadata {revision}")
    pdf.drawString(60, 760, "Synthetic native Paperless version contract")
    pdf.drawString(60, 730, marker)
    pdf.drawString(60, 700, "The visible text is identical in both revisions.")
    pdf.save()
    return output.getvalue()


def main():
    os.umask(0o077)
    DIRECTORY.mkdir(parents=True, mode=0o700, exist_ok=True)
    if (DIRECTORY / "result.private.json").exists():
        print(json.dumps({"status": "ALREADY_VERIFIED", "new_uploads": 0}))
        return
    inspected = json.loads(subprocess.check_output(
        ["docker", "inspect", "pdkp-restore-v4-paperless-1"], text=True
    ))[0]
    assert inspected["State"]["Running"]
    assert inspected["HostConfig"]["PortBindings"]["8000/tcp"] == [
        {"HostIp": "127.0.0.1", "HostPort": "18090"}
    ]
    env = dict(value.split("=", 1) for value in inspected["Config"]["Env"])
    assert env.get("PAPERLESS_DBNAME") not in {None, "paperless"}
    assert BASE == "http://127.0.0.1:18090"
    pilot = json.loads(PILOT_STATE.read_text())["domains"]["home"]
    admin = json.loads((ROOT / "local/paperless.lab.json").read_text())["PAPERLESS_ADMIN_TOKEN"]
    state = json.loads(STATE.read_text()) if STATE.exists() else {"marker": uuid4().hex}
    save(STATE, state)
    bodies = [fixture(state["marker"], revision) for revision in (1, 2)]
    assert bodies[0] != bodies[1]
    for index, body in enumerate(bodies, 1):
        path = DIRECTORY / f"synthetic-revision-{index}.pdf"
        if not path.exists():
            path.write_bytes(body)
    with closing(Paperless(BASE, pilot["source_token"])) as restricted, closing(Paperless(BASE, admin)) as reader:
        visible = sorted(row["id"] for row in restricted.objects("documents"))
        assert len(visible) == 1, "QA source visibility changed; do not expand this case"
        with httpx.Client(base_url=BASE, headers={
            "Authorization": "Token " + admin, "Accept": "application/json; version=10"
        }, timeout=30, follow_redirects=False, trust_env=False) as client:
            def request(method, path, **kwargs):
                response = client.request(method, path, **kwargs)
                response.raise_for_status()
                return response.json() if response.status_code != 204 else None

            def completed(task_key):
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline:
                    rows = request("GET", "/api/tasks/", params={"task_id": state[task_key]})["results"]
                    if rows and rows[0]["status"] in {"success", "failure"}:
                        save(DIRECTORY / (task_key + ".private.json"), rows[0])
                        assert rows[0]["status"] == "success", "Inspect the private task receipt"
                        return
                    time.sleep(1)
                raise RuntimeError("Task still pending; rerun resumes this same task ID")

            title = "Acceptance synthetic version contract " + state["marker"]
            if "initial_task" not in state:
                assert not state.get("initial_submitting"), "Reconcile an ambiguous upload; never resubmit it"
                state["initial_count"] = request("GET", "/api/documents/", params={"page_size": 1})["count"]
                state["initial_submitting"] = True
                save(STATE, state)
                state["initial_task"] = request("POST", "/api/documents/post_document/",
                    data={"title": title}, files={"document": ("version-one.pdf", bodies[0], "application/pdf")})
                save(STATE, state)
            if "document_id" not in state:
                completed("initial_task")
                rows = request("GET", "/api/documents/", params={"title__iexact": title})["results"]
                assert len(rows) == 1
                state["document_id"] = rows[0]["id"]
                before = reader.get_document(state["document_id"], {})
                assert before and before.content.strip() and before.version_id == before.id
                state["before"] = {
                    "fingerprint": before.fingerprint, "metadata_revision": before.metadata_revision,
                    "version_id": before.version_id, "versions": len(before.raw["versions"]),
                    "protected": {key: before.raw.get(key) for key in ("owner", "tags", "permissions")},
                }
                save(STATE, state)
            identifier = state["document_id"]
            if "update_task" not in state:
                assert not state.get("update_submitting"), "Reconcile an ambiguous update; never resubmit it"
                state["update_submitting"] = True
                save(STATE, state)
                state["update_task"] = request("POST", f"/api/documents/{identifier}/update_version/",
                    data={"version_label": "Synthetic revision two"},
                    files={"document": ("version-two.pdf", bodies[1], "application/pdf")})
                save(STATE, state)
            completed("update_task")
            after = reader.get_document(identifier, {})
            before = state["before"]
            assert after and after.id == identifier and after.version_id != before["version_id"]
            assert len(after.raw["versions"]) == before["versions"] + 1
            assert after.fingerprint == before["fingerprint"], "Only PDF metadata should change"
            assert after.metadata_revision != before["metadata_revision"]
            assert {key: after.raw.get(key) for key in before["protected"]} == before["protected"]
            original = client.get(f"/api/documents/{identifier}/download/", params={"original": "true"})
            original.raise_for_status()
            assert hashlib.sha256(original.content).digest() == hashlib.sha256(bodies[1]).digest()
            state["version_verified"] = True
            save(STATE, state)
            if not state.get("trashed"):
                request("DELETE", f"/api/documents/{identifier}/")
                state["trashed"] = True
                save(STATE, state)
            assert request("GET", "/api/documents/", params={"page_size": 1})["count"] == state["initial_count"]
            assert sorted(row["id"] for row in restricted.objects("documents")) == visible
    proof = {
        "status": "PASS", "paperless_version": "3.4.0", "endpoint": BASE,
        "same_root_id": True, "same_ocr": True, "versions_before": before["versions"],
        "versions_after": before["versions"] + 1, "metadata_revision_changed": True,
        "latest_original_download_matches": True, "owner_tags_acl_preserved": True,
        "source_actor_visibility_unchanged": True, "fixture_recoverably_trashed": True,
        "production_writes": 0, "pif_runs": 0, "inference_calls": 0,
        "minimal_publisher_identity_test": "NOT_RUN",
    }
    save(DIRECTORY / "result.private.json", proof)
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
