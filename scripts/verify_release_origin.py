"""Verify an existing signed tag and a successful trusted CI run, no deployment."""

import argparse
import json
import re
import subprocess
from pathlib import Path

from scripts.ci_candidate import REPOSITORY, TAG, digest, verify


def api(path):
    result = subprocess.run(
        ["gh", "api", "repos/" + REPOSITORY + "/" + path], capture_output=True, check=True
    )
    return json.loads(result.stdout)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--candidate", type=Path)
    args = parser.parse_args()
    assert re.fullmatch(r"[1-9][0-9]{0,19}", args.run) and TAG.fullmatch(args.tag)
    run = api("actions/runs/" + args.run)
    assert run["repository"]["full_name"] == REPOSITORY and run["head_repository"]["full_name"] == REPOSITORY
    assert run["event"] in ["push", "workflow_dispatch"] and run["head_branch"] in ["air-dev", "develop", "main"]
    if "-rc." not in args.tag:
        assert run["head_branch"] == "main", "Stable releases must use the production source branch"
    assert (
        run["status"] == "completed"
        and run["conclusion"] == "success"
        and run["path"] == ".github/workflows/ci.yml"
    )
    ref = api("git/ref/tags/" + args.tag)["object"]
    assert ref["type"] == "tag", "Create an annotated signed tag; do not let a workflow invent one"
    tag = api("git/tags/" + ref["sha"])
    assert tag["verification"]["verified"] is True, "GitHub must verify the existing tag signature"
    assert tag["object"]["type"] == "commit" and tag["object"]["sha"] == run["head_sha"]
    if args.candidate:
        candidate = verify(args.candidate, require_airflow=True)
        assert candidate["commit"] == run["head_sha"] and candidate["version"] == TAG.fullmatch(args.tag)[1]
        assert candidate["ci_run_id"] == int(args.run)
        pinned = re.findall(r"^Candidate-SHA256: ([a-f0-9]{64})$", tag["message"], re.M)
        assert pinned == [digest(args.candidate / "candidate.json")], (
            "Signed tag must bind the exact candidate manifest"
        )
    value = {
        "status": "PASS",
        "repository": REPOSITORY,
        "commit": run["head_sha"],
        "tag": args.tag,
        "ci_run": int(args.run),
        "signed_tag_verified": True,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, indent=2) + "\n")
    print(json.dumps(value))


if __name__ == "__main__":
    main()
