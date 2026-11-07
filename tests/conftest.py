"""Legacy Paperless mutations require the original disposable archive."""

import os

import pytest

from scripts.qa_guard import require_legacy_archive_available


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    if item.path.name == "test_paperless_e2e.py" and os.environ.get("PDKP_E2E") == "yes":
        try:
            require_legacy_archive_available()
        except RuntimeError as exc:
            pytest.fail(str(exc), pytrace=False)
