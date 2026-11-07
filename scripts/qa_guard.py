"""Keep historical mutating QA drivers away from the promoted archive."""

from pathlib import Path

from scripts.lab_env import ROOT


def require_legacy_archive_available(root: Path = ROOT):
    # Any cutover journal requires operator review, including interrupted/rolled
    # back operations. Do not infer that port18080 is a disposable archive.
    marker = root / "local/production/paperless-cutover.private.json"
    if marker.exists():
        raise RuntimeError(
            "Historical QA targets port18080, now managed by the production cutover. "
            "Use the isolated clone drivers on18090; no legacy archive mutation was attempted."
        )
