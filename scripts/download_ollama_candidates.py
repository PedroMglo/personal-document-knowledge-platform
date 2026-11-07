"""Fetch public candidate weights through a disposable, document-free daemon.

This program never calls generation/embedding endpoints. Registry transfer is
allowed only in this download container, separate from network-none inference.
"""

import concurrent.futures
import http.client
import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

MODELS = ["qwen3-vl:4b-instruct-q4_K_M", "gemma4:e2b-it-q4_K_M"]
BASE = "http://127.0.0.1:11434"
ROOT = Path("/results")


def request(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(req, timeout=3600)


def pull_once(model):
    started = time.monotonic()
    last_print = 0
    with request("/api/pull", {"model": model, "stream": True}) as response:
        for raw in response:
            event = json.loads(raw)
            if event.get("error"):
                path = ROOT / (model.split(":")[0] + ".error.private.json")
                path.write_text(json.dumps({"model": model, "error": event["error"]}) + "\n")
                path.chmod(0o600)
                raise RuntimeError("Official model download failed; inspect private download evidence")
            completed, total = event.get("completed", 0), event.get("total", 0)
            now = time.monotonic()
            if total and now - last_print > 30:
                print(
                    json.dumps(
                        {
                            "model": model,
                            "completed_bytes": completed,
                            "layer_total_bytes": total,
                            "layer_percent": round(completed / total * 100),
                        }
                    ),
                    flush=True,
                )
                last_print = now
    with request("/api/tags") as response:
        installed = json.load(response)["models"]
    row = next(r for r in installed if r["name"] == model)
    with request("/api/show", {"model": model}) as response:
        show = json.load(response)
    if show.get("remote_model") or show.get("remote_host"):
        raise RuntimeError("Remote model refused")
    result = {
        "model": model,
        "digest": row["digest"],
        "bytes": row["size"],
        "details": row.get("details"),
        "capabilities": show.get("capabilities"),
        "elapsed_seconds": time.monotonic() - started,
        "status": "downloaded_not_benchmarked",
        "inference_calls": 0,
    }
    path = ROOT / (model.split(":")[0] + ".download.json")
    path.write_text(json.dumps(result, indent=2) + "\n")
    path.chmod(0o600)
    print(json.dumps(result), flush=True)
    return result


def pull(model):
    # A completed model is verified by the daemon again; incomplete layers are
    # resumed by Ollama. One failed transfer must not discard the other result.
    for attempt in range(1, 4):
        try:
            result = pull_once(model)
            path = ROOT / (model.split(":")[0] + ".status.json")
            path.write_text(json.dumps({"model": model, "status": result["status"], "attempt": attempt}) + "\n")
            path.chmod(0o600)
            return result
        except (OSError, ValueError, RuntimeError, http.client.HTTPException) as exc:
            status = {
                "model": model,
                "status": "retrying" if attempt < 3 else "download_failed",
                "attempt": attempt,
                "error_type": type(exc).__name__,
                "inference_calls": 0,
            }
            path = ROOT / (model.split(":")[0] + ".status.json")
            path.write_text(json.dumps(status, indent=2) + "\n")
            path.chmod(0o600)
            print(json.dumps(status), flush=True)
            if attempt < 3:
                time.sleep(10)
    return status


def main():
    os.umask(0o077)
    ROOT.mkdir(mode=0o700, exist_ok=True)
    with request("/api/version") as response:
        version = json.load(response)["version"]
    if version != "0.40.13":
        raise RuntimeError("Download runtime changed; review before proceeding")
    print(
        json.dumps(
            {
                "download_runtime": version,
                "models": MODELS,
                "private_documents_mounted": False,
                "inference_calls": 0,
            }
        ),
        flush=True,
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(pull, MODELS))
    path = ROOT / "model_downloads.json"
    path.write_text(
        json.dumps({"runtime": version, "models": results, "host_modified": False,
                    "status": "downloaded" if all(r["status"] == "downloaded_not_benchmarked" for r in results) else "partial"}, indent=2) + "\n"
    )
    path.chmod(0o600)


if __name__ == "__main__":
    main()
