from types import SimpleNamespace

import pytest

from knowledge.auth import Denied
from knowledge.pif_delivery import fetch_execution_audit


def window_forbidden(*args):
    pytest.fail("Complete audit must never fall back to the project window")


def test_complete_audit_uses_official_sdk_and_can_be_reused_without_network():
    events = [{"event": "inference_completed", "body": {"run_id": "synthetic-run"}}]
    called = []
    client = SimpleNamespace(audit=lambda run: called.append(run) or events, request=window_forbidden)
    assert fetch_execution_audit(client, "synthetic-run", "run-snapshot-v1") == events
    assert fetch_execution_audit(client, "synthetic-run", "run-snapshot-v1", events) == events
    assert called == ["synthetic-run"]


@pytest.mark.parametrize("events", [[{"body": {"run_id": "another-run"}}], [{"body": None}], ["invalid"], {}])
def test_foreign_or_malformed_supplied_audit_fails_closed(events):
    with pytest.raises(Denied):
        fetch_execution_audit(SimpleNamespace(request=window_forbidden), "synthetic-run", "run-snapshot-v1", events)


def test_missing_sdk_or_failed_complete_proof_has_no_legacy_fallback():
    with pytest.raises(Denied):
        fetch_execution_audit(SimpleNamespace(request=window_forbidden), "synthetic-run", "run-snapshot-v1")

    def fail(run):
        raise RuntimeError("synthetic audit incomplete")

    with pytest.raises(RuntimeError):
        fetch_execution_audit(SimpleNamespace(audit=fail, request=window_forbidden), "synthetic-run", "run-snapshot-v1")
