"""Install this trusted repository's hooks without changing global Git/signing."""

import subprocess
from pathlib import Path


def main():
    root = Path(
        subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True
        ).stdout.strip()
    )
    assert root == Path(__file__).resolve().parents[1]
    existing = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"], capture_output=True, text=True
    ).stdout.strip()
    assert existing in ["", ".githooks"], "Review the existing hook policy instead of replacing it"
    subprocess.run(["git", "config", "core.hooksPath", ".githooks"], check=True)
    print("Project source guards enabled; global configuration and signing unchanged")


if __name__ == "__main__":
    main()
