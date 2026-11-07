"""Check public current documentation and diagram artifacts without network access."""

import hashlib
import json
import re
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
REQUIRED = [
    "README.md",
    "docs/README.md",
    "docs/DAILY_USE.md",
    "docs/PAPERLESS_GUIDE.md",
    "docs/REPOSITORY_MAP.md",
    "docs/ARCHITECTURE.md",
    "docs/DOCUMENTATION_VALIDATION.md",
    "docs/architecture/index.html",
    "docs/architecture/diagram.js",
    "docs/architecture/diagram.css",
    "docs/architecture/layout.json",
    "docs/architecture/assets/platform.svg",
    "docs/architecture/assets/platform.png",
]


def anchors(markdown):
    found = set(re.findall(r'<a\s+id="([^"]+)"', markdown))
    for heading in re.findall(r"^#{1,6}\s+(.+)$", markdown, re.M):
        # GitHub retains Unicode letters and removes punctuation.
        slug = re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")
        found.add(slug)
    return found


def main():
    failures = []
    for name in REQUIRED:
        if not (ROOT / name).is_file():
            failures.append(f"Missing required artifact: {name}")
    documents = [ROOT / "README.md", ROOT / "E2E_VALIDATION_REPORT.md"] + sorted(
        p for p in (ROOT / "docs").rglob("*.md") if "history" not in p.relative_to(ROOT / "docs").parts
    )
    checked = 0
    for document in documents:
        markdown = re.sub(r"```.*?```", "", document.read_text(), flags=re.S)
        for destination in re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", markdown):
            destination = destination.strip().strip("<>")
            parsed = urlsplit(destination)
            if parsed.scheme or parsed.netloc:
                continue
            target = (document.parent / unquote(parsed.path)).resolve() if parsed.path else document
            checked += 1
            if not target.is_relative_to(ROOT) or not target.exists():
                failures.append(f"{document.relative_to(ROOT)}: missing local link {destination}")
            elif parsed.fragment and target.suffix == ".md":
                if unquote(parsed.fragment) not in anchors(target.read_text()):
                    failures.append(f"{document.relative_to(ROOT)}: missing anchor {destination}")
    model = json.loads((ROOT / "docs/architecture/layout.json").read_text())
    digest = hashlib.sha256((ROOT / "docs/architecture/layout.json").read_bytes()).hexdigest()
    svg = ET.parse(ROOT / "docs/architecture/assets/platform.svg").getroot()
    with Image.open(ROOT / "docs/architecture/assets/platform.png") as png:
        if png.info.get("layout_sha256") != digest or svg.get("data-layout-sha256") != digest:
            failures.append("Diagram model changed; run make diagrams before delivery")
        if png.size != (model["width"], model["height"]) or svg.get("viewBox") != (
            f"0 0 {model['width']} {model['height']}"
        ):
            failures.append("Diagram dimensions do not match layout.json; run make diagrams")
    for failure in failures:
        print(failure, file=sys.stderr)
    print(
        json.dumps(
            {
                "documents": len(documents),
                "local_links": checked,
                "failures": len(failures),
                "network_used": False,
                "historical_internal_links_checked": False,
            }
        )
    )
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
