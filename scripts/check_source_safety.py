"""Source publication guard: path allowlist and narrow credential signatures.

This guard is not a complete secret scanner. It never inspects local runtime data.
"""

import argparse
import re
import subprocess

from scripts.package_candidate import source_files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true")
    args = parser.parse_args()
    command = (
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"]
        if args.staged
        else ["git", "ls-files", "-z"]
    )
    paths = subprocess.run(command, capture_output=True, check=True).stdout.split(b"\0")
    allowed = {str(p) for p in source_files()}
    checked = 0
    for raw in paths:
        if not raw:
            continue
        name = raw.decode()
        assert name in allowed, "Path outside reviewed source allowlist: " + name
        body = subprocess.run(["git", "show", ":" + name], capture_output=True, check=True).stdout
        assert not re.search(rb"^-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", body, re.M), (
            "Private key in source: " + name
        )
        assert not re.search(rb"\b(?:ghp_|github_pat_)[A-Za-z0-9_]{36,}\b", body), (
            "Possible GitHub token: " + name
        )
        checked += 1
    print(f"Source guard: {checked} allowed paths; local runtime excluded")


if __name__ == "__main__":
    main()
