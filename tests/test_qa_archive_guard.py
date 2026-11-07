import importlib

import pytest

from scripts.qa_guard import require_legacy_archive_available


@pytest.mark.parametrize("module,entry", [
    ("scripts.lab_bootstrap", "main"),
    ("scripts.lab_paperless", "setup"),
    ("scripts.e2e_pif_050", "archive_setup"),
])
def test_promoted_archive_refused_before_any_side_effect(tmp_path, monkeypatch, module, entry):
    marker = tmp_path / "local/production/paperless-cutover.private.json"
    marker.parent.mkdir(parents=True)
    marker.write_text('{"status":"PASS"}')
    target = importlib.import_module(module)
    monkeypatch.setattr(target, "ROOT", tmp_path)

    def forbidden(*args, **kwargs):
        pytest.fail("No network or container operation may precede archive admission")

    if module.endswith("lab_bootstrap"):
        monkeypatch.setattr(target.subprocess, "run", forbidden)
    else:
        monkeypatch.setattr(target.httpx, "Client", forbidden)
    with pytest.raises(RuntimeError, match="Historical QA targets"):
        getattr(target, entry)(*([{}] if entry == "archive_setup" else []))


def test_fresh_disposable_checkout_can_prepare_archive(tmp_path):
    require_legacy_archive_available(tmp_path)
