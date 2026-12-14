"""Resolve private source identities for the index DAG's opaque mapped work."""

import json
import logging
import sys
from contextlib import suppress
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from pipelines.paperless_index import stage_document
from sources.pdkp_paperless_inventory import digest

from .index_activation import activate_index, revoke_index
from .index_selection import select_work
from .paperless_pages import ScanSuperseded


def prepare(*, run_dir: str, max_documents: int, paperless: dict, **scope) -> dict:
    if type(max_documents) is not int or max_documents < 1:
        raise ValueError("An approved mapping limit is required")
    directory = Path(run_dir)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    plan_path = directory / "selection.json"
    identity = {"load_ids": scope["load_ids"], "policy_sha256": digest([scope["policy"], scope["page_policy"]])}
    plan = json.loads(plan_path.read_text()) if plan_path.is_file() else None
    if plan is not None and plan["identity"] != identity:
        raise ValueError("The work plan does not match this run's verified inventory and policy")
    selection = select_work(**scope)
    revoke_scope = {key: value for key, value in scope.items() if key != "page_policy"}
    for identifier in selection.revocations:
        revoke_index(**revoke_scope, paperless=paperless, paperless_id=identifier)
    if plan is not None:
        return {"targets": list(plan["targets"]), "revoked": plan["revoked"], "remaining": plan["remaining"]}
    # Rotate the work selected on a later scan so a repeatedly failing document
    # cannot permanently occupy a slot in a bounded window.
    candidates = sorted(selection.candidates, key=lambda target: digest([scope["load_ids"], target.paperless_id]))
    entries = {
        uuid4().hex: {"paperless_id": target.paperless_id, "source_uuid": str(target.source_uuid),
                      "reindex_nonce": str(target.reindex_nonce) if target.reindex_nonce else None}
        for target in candidates[:max_documents]
    }
    revoked, remaining = len(selection.revocations), len(candidates) - len(entries)
    plan = {"identity": identity, "targets": entries, "revoked": revoked, "remaining": remaining}
    temporary_path = None
    try:
        with NamedTemporaryFile(dir=directory, mode="w", delete=False) as temporary:
            temporary_path = Path(temporary.name)
            json.dump(plan, temporary)
        temporary_path.replace(plan_path)
    finally:
        if temporary_path is not None:
            with suppress(FileNotFoundError):
                temporary_path.unlink()
    return {"targets": list(entries), "revoked": revoked, "remaining": remaining}


def apply_target(*, action: str, run_dir: str, target: str, load_ids: list[str], policy: dict, page_policy: dict,
                 **arguments) -> dict:
    plan = json.loads((Path(run_dir) / "selection.json").read_text())
    if (plan["identity"] != {"load_ids": load_ids, "policy_sha256": digest([policy, page_policy])}
            or target not in plan["targets"]):
        raise ValueError("The work reference does not belong to this verified inventory and policy")
    source = plan["targets"][target]
    if action == "stage":
        return stage_document(load_ids=load_ids, policy=policy, page_policy=page_policy, **source, **arguments)
    if action == "publish":
        return activate_index(load_ids=load_ids, policy=policy, page_policy=page_policy,
                              paperless_id=source["paperless_id"], **arguments)
    raise ValueError("Unknown index task action")


if __name__ == "__main__":
    logging.getLogger("dlt").setLevel(logging.CRITICAL)
    try:
        options = json.load(sys.stdin)
        action = options.pop("action")
        result = prepare(**options) if action == "prepare" else apply_target(action=action, **options)
    except ScanSuperseded:
        result = {"scan_superseded": True}
    except Exception as error:
        print(f"Paperless index task failed ({type(error).__name__})", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))
