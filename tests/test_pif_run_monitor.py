from types import SimpleNamespace

import pytest

from scripts import pif_run_monitor as monitor


def test_long_observer_uses_same_run_and_detects_retry_before_repeating_client_work(monkeypatch):
    states = iter([{"state": "running", "attempt": 1}, {"state": "running", "attempt": 2}])
    cancelled = []
    seen = []
    client = SimpleNamespace(
        status=lambda identifier: seen.append(identifier) or next(states),
        cancel=lambda identifier: cancelled.append(identifier),
    )
    monkeypatch.setattr(monitor.time, "sleep", lambda _: None)
    with pytest.raises(RuntimeError, match="retry"):
        monitor.wait_existing(client, "same-run", timeout=14400)
    assert seen == ["same-run", "same-run"] and cancelled == ["same-run"]


def test_observer_timeout_preserves_running_job_without_submit_retry_or_cancel(monkeypatch):
    clock = iter([0, 2])
    monkeypatch.setattr(monitor.time, "monotonic", lambda: next(clock))
    client = SimpleNamespace(
        status=lambda _: {"state": "running", "attempt": 1},
        cancel=lambda _: pytest.fail("Observer expiry is not a job failure"),
    )
    with pytest.raises(monitor.ObservationTimeout):
        monitor.wait_existing(client, "same-run", timeout=1)


@pytest.mark.parametrize("state", ["succeeded", "partially_succeeded", "failed", "cancelled"])
def test_terminal_state_is_returned_without_promoting_partial_to_success(state):
    status = {"state": state, "attempt": 1}
    client = SimpleNamespace(status=lambda _: status)
    assert monitor.wait_existing(client, "same-run", timeout=14400) == status
