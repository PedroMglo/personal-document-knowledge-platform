from types import SimpleNamespace

import pytest

from knowledge import pif_sync


def test_one_failed_domain_does_not_starve_other_domains(monkeypatch):
    names = ["failed", "healthy", "waiting", "disabled"]
    registry = SimpleNamespace(domains=[SimpleNamespace(id=n, enabled=n != "disabled") for n in names])
    monkeypatch.setattr(pif_sync.Bindings, "load", lambda: SimpleNamespace(domains={}))
    attempted = []

    def reconcile(registry, domain, binding):
        attempted.append(domain.id)
        if domain.id == "failed":
            raise RuntimeError("Synthetic sensitive diagnostic must never escape")
        return {"processed": int(domain.id == "healthy"), "pending_pif_runs": int(domain.id == "waiting")}

    monkeypatch.setattr(pif_sync, "_reconcile_pif_domain", reconcile)
    with pytest.raises(pif_sync.PIFReconciliationFailed) as failed:
        pif_sync.reconcile_pif(registry)
    assert attempted == ["failed", "healthy", "waiting"]
    report = failed.value.summary
    assert report["processed"] == 1 and report["pending_pif_runs"] == 1
    assert report["status"] == "partial_failure"
    assert report["domain_results"]["failed"] == {"state": "failed", "error_code": "RuntimeError"}
    assert "sensitive" not in str(report) and "sensitive" not in str(failed.value)


def test_process_interrupt_is_not_swallowed(monkeypatch):
    registry = SimpleNamespace(domains=[SimpleNamespace(id="test", enabled=True)])
    monkeypatch.setattr(pif_sync.Bindings, "load", lambda: SimpleNamespace(domains={}))

    def stop(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(pif_sync, "_reconcile_pif_domain", stop)
    with pytest.raises(KeyboardInterrupt):
        pif_sync.reconcile_pif(registry)


@pytest.mark.parametrize("state", ["partially_succeeded", "failed", "cancelled", "running"])
def test_incomplete_run_cannot_read_content_or_activate_sql(state, monkeypatch):
    from knowledge import pif_delivery
    from knowledge.auth import Denied

    def forbidden(*args, **kwargs):
        pytest.fail("Incomplete execution must be rejected before content/SQL access")

    monkeypatch.setattr(pif_delivery, "connection", forbidden)
    monkeypatch.setattr(pif_delivery, "Paperless", forbidden)
    client = SimpleNamespace(
        status=lambda run: {"id": run, "project": "synthetic", "state": state, "pipeline": "test"},
        request=forbidden,
    )
    with pytest.raises(Denied, match="Successful scoped PIF execution"):
        pif_delivery.activate_delivery(
            None,
            None,
            None,
            client=client,
            run_id="synthetic-run",
            project="synthetic",
            pipeline="test",
            target_ids=[],
            processor_release="test@1.0.0",
            metrics={},
            execution_profile="source",
        )


def test_sync_defaults_to_pif_and_never_logs_arbitrary_exception_summary(monkeypatch, capsys):
    import sys

    from knowledge import cli, sync
    from knowledge.config import Registry

    class UntrustedFailure(Exception):
        summary = {"credential": "synthetic-secret-must-not-escape"}

    monkeypatch.setattr(Registry, "load", lambda path: Registry(domains=[]))
    monkeypatch.setattr(sys, "argv", ["knowledge", "sync"])

    def fail(registry, mode):
        assert mode == "pif"
        raise UntrustedFailure("synthetic-secret-must-not-escape")

    monkeypatch.setattr(sync, "reconcile", fail)
    with pytest.raises(SystemExit) as stopped:
        cli.main()
    assert stopped.value.code == 1
    output = capsys.readouterr().out
    assert "UntrustedFailure" in output and "synthetic-secret" not in output
