"""Read-only audit: clone Office tasks must not appear in the source archive."""

import hashlib
import json

import httpx

from scripts.e2e_pif_prepare import save
from scripts.lab_env import ROOT


def main():
    directory = ROOT / "local/e2e_real/office-v4"
    state = json.loads((directory / "state.private.json").read_text())
    baseline = json.loads((ROOT / "local/e2e_real/restore_drill_v4/state.private.json").read_text())
    tokens = json.loads((ROOT / "local/paperless.lab.json").read_text())
    attempts = {identifier for ids in state.get("task_attempts", {}).values() for identifier in ids}
    report = {"read_only": True, "known_clone_tasks_checked": len(attempts)}
    with httpx.Client(base_url="http://127.0.0.1:18080", trust_env=False,
                      follow_redirects=False, timeout=120, headers={
                          "Authorization": "Token " + tokens["PAPERLESS_ADMIN_TOKEN"],
                          "Accept": "application/json; version=10",
                      }) as client:
        def get(path, **kwargs):
            response = client.get(path, **kwargs)
            response.raise_for_status()
            return response
        report["document_count_unchanged"] = get("/api/documents/").json()["count"] == baseline["paperless_document_count"]
        report["private_original_hashes_match"] = all(
            hashlib.sha256(get(f"/api/documents/{item['id']}/download/",
                               params={"original": "true"}).content).hexdigest() == item["sha256"]
            for item in baseline["original_hashes"].values()
        )
        found = 0
        for identifier in attempts:
            data = get("/api/tasks/", params={"task_id": identifier}).json()
            found += len(data["results"] if isinstance(data, dict) else data)
        report["known_clone_tasks_in_source"] = found
        report["clone_titles_in_source"] = get("/api/documents/", params={
            "title__icontains": "Office validation", "page_size": 100,
        }).json()["count"]
    report["status"] = "PASS" if (
        report["document_count_unchanged"] and report["private_original_hashes_match"]
        and found == 0 and report["clone_titles_in_source"] == 0
    ) else "FAIL"
    save(directory / "source-audit.private.json", report)
    print(json.dumps(report))
    if report["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}))
        raise SystemExit(1) from None
