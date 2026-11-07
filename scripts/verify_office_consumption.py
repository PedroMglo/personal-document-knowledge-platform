"""Real per-format REST RAG and MCP on the five PIF-indexed synthetic files.

No reindexing or SQL writes. Full answers stay private; SQL hashes must remain
unchanged. Explicitly tests the PPTX even when extraction has no accepted facts.
"""

import json
import os
import sys
from datetime import datetime, timezone

from knowledge.config import Registry
from scripts import e2e_source050_deferred as qa
from scripts.e2e_pif_prepare import save
from scripts.e2e_source050_restore import table_fingerprints
from scripts.lab_env import ROOT, configure


def main():
    os.umask(0o077)
    configure()
    source = ROOT / "local/e2e_real/office-pif-050-qwen8-v111"
    state = json.loads((source / "state.private.json").read_text())
    extraction = json.loads((source / "result.json").read_text())
    assert extraction["status"] in {"PASS", "PARTIAL"} and extraction["llm_calls"] == 5
    assert extraction["local_gpu_verified"] and extraction["content_mode"] == "archive_pages"
    fixtures = json.loads((ROOT / "local/e2e_real/office-v4/state.private.json").read_text())["documents"]
    os.environ.update(state["environment"])
    registry = Registry.model_validate(state["registry"])
    domain = registry.domain(state["domain"]["id"])
    assert domain.database.startswith("e2e_office_ai_")
    directory = source / ("consumption-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    directory.mkdir(mode=0o700)
    save(source / "consumption.latest.private.json", {"directory": str(directory)})
    qa.DIRECTORY = directory
    questions = {
        "docx": "Como deve ser guardada a bicicleta segundo o manual?",
        "xlsx": "O telescópio de ensaio está fisicamente confirmado?",
        "pptx": "Que atividades estão previstas no projeto científico sintético?",
        "odt": "A que tipo de equipamento se refere a garantia?",
        "eml": "Que ação pede a mensagem acerca da bicicleta?",
    }
    state["client_questions"] = {kind: {"question": question, "source_id": fixtures[kind]}
                                  for kind, question in questions.items()}
    state["client_questions"]["unknown"] = {"question": "Qual é o número de série do equipamento fotográfico?", "source_id": None}
    state["mcp_question"] = state["client_questions"]["pptx"]
    state["verify_semantic"] = True
    before = table_fingerprints(domain.database)
    result = qa.check_clients(state, registry, domain, "office", partial=False)
    assert len(result["rag_cases"]) == 6 and result["mcp_local_gpu_rag"]
    assert before == table_fingerprints(domain.database)
    result.update(sql_values_unchanged=True, no_new_pif_execution=True,
                  extraction_factual_formats=extraction["formats_with_validated_facts"],
                  extraction_quality_is_partial=extraction["status"] == "PARTIAL")
    save(directory / "result.json", result)
    print(json.dumps(result), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        save(ROOT / "local/e2e_real/office-consumption-error.private.json", {
            "type": type(exc).__name__, "traceback": traceback.format_exc()})
        print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__, "details": "private"}), flush=True)
        sys.exit(1)
