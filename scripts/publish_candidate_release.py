"""Publish one existing signed tag and unchanged candidate. Never rebuild/upload private data."""

import argparse
import json
import subprocess
from pathlib import Path

from scripts.ci_candidate import REPOSITORY, TAG, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    value = verify(args.directory)
    assert TAG.fullmatch(args.tag) and TAG.fullmatch(args.tag)[1] == value["version"]
    assert (
        "-rc." in args.tag
        or json.loads((args.directory / "release-gates.json").read_text())["stable_release_approved"]
    )
    previous = subprocess.run(["gh", "release", "view", args.tag, "--repo", REPOSITORY], capture_output=True)
    assert previous.returncode != 0, "An existing release is immutable; choose a new version"
    command = [
        "gh",
        "release",
        "create",
        args.tag,
        "--repo",
        REPOSITORY,
        "--verify-tag",
        "--target",
        value["commit"],
        "--title",
        args.tag,
        "--notes-file",
        str(args.directory / "release-notes.md"),
    ]
    if "-rc." in args.tag:
        command += ["--prerelease"]
    command += [
        str(args.directory / name)
        for name in ["candidate.json", "dev-smoke.json", "release-gates.json", "knowledge-image.tar.gz"]
    ]
    subprocess.run(command, check=True)
    print(json.dumps({"status": "RELEASE_PUBLISHED", "tag": args.tag, "image_rebuilt": False}))


if __name__ == "__main__":
    main()
