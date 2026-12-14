"""Create and verify an owner-signed tag binding one tested candidate digest."""

import argparse
import subprocess
import tempfile
from pathlib import Path

from scripts.ci_candidate import TAG, digest, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--push", action="store_true")
    args = parser.parse_args()
    candidate = verify(args.directory, require_airflow=True)
    assert TAG.fullmatch(args.tag) and TAG.fullmatch(args.tag)[1] == candidate["version"]
    result = subprocess.run(["git", "status", "--porcelain"], capture_output=True, check=True)
    assert not result.stdout, "Review and commit source changes before signing a release"
    message = (
        f"Personal Document & Knowledge Platform {args.tag}\n\n"
        f"Candidate-SHA256: {digest(args.directory / 'candidate.json')}\n"
        f"Image-ID: {candidate['image_id']}\nCI-Run: {candidate['ci_run_id']}\n"
    )
    with tempfile.NamedTemporaryFile(mode="w", prefix="pdkp-tag-", suffix=".txt") as notes:
        notes.write(message)
        notes.flush()
        subprocess.run(
            ["git", "tag", "--sign", args.tag, candidate["commit"], "--file", notes.name], check=True
        )
    subprocess.run(["git", "verify-tag", args.tag], check=True)
    if args.push:
        subprocess.run(["git", "push", "origin", "refs/tags/" + args.tag], check=True)


if __name__ == "__main__":
    main()
