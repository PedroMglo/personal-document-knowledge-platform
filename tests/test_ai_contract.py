from copy import deepcopy

import pytest

from knowledge.ai_contract import InvalidAIOutput, validate_extraction

TEXT = "Na cozinha, pavimento cerâmico SYN-42. Equipamento previsto: ACME M200."
ENTITY = {
    "kind": "material",
    "label": "Pavimento",
    "room": "cozinha",
    "manufacturer": None,
    "model": None,
    "reference": "SYN-42",
    "value": "cerâmico",
    "unit": None,
    "status": "documented",
    "evidence": {"page": 2, "quote": "Na cozinha, pavimento cerâmico SYN-42."},
}


def check(output):
    return validate_extraction(
        output,
        text=TEXT,
        physical_page=2,
        source_id="synthetic-source",
        source_revision="r1",
        paperless_id=123,
        run_id="run-1",
        model_revision="digest1",
    )


def test_valid_output_is_proposal_with_trusted_provenance_and_stable_identity():
    rows, rejected = check({"entities": [ENTITY, ENTITY]})
    assert not rejected and len(rows) == 1
    assert rows[0]["validation_state"] == "proposed"
    assert rows[0]["record_type"] == "home.material.v1"
    assert rows[0]["entity_id"] == check({"entities": [ENTITY]})[0][0]["entity_id"]
    assert TEXT[rows[0]["evidence_start"] : rows[0]["evidence_end"]] == rows[0]["evidence_quote"]


@pytest.mark.parametrize(
    "mutation",
    [{"destination": "private.accounts"}, {"status": "physically_confirmed"}, {"kind": "arbitrary_sql"}],
)
def test_llm_cannot_choose_destination_or_claim_physical_confirmation(mutation):
    entity = {**deepcopy(ENTITY), **mutation}
    with pytest.raises(InvalidAIOutput):
        check({"entities": [entity]})


def test_wrong_page_nonliteral_quote_and_unsupported_fields_are_rejected():
    wrong_page = deepcopy(ENTITY)
    wrong_page["evidence"]["page"] = 3
    invented_quote = deepcopy(ENTITY)
    invented_quote["evidence"]["quote"] = "Texto inexistente."
    hallucinated_model = {**deepcopy(ENTITY), "model": "Inventado-999"}
    rows, rejected = check({"entities": [wrong_page, invented_quote, hallucinated_model]})
    assert not rows
    assert [r["reason"] for r in rejected] == [
        "wrong_physical_page",
        "evidence_not_in_source",
        "unsupported_field",
    ]


def test_plugin_vendors_the_same_pure_grounding_policy():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert (root / "airflow/scripts/pdkp_ai/grounding.py").read_bytes() == (
        root / "processors/home_ai/pif_home_ai/_grounding.py"
    ).read_bytes()


def test_ollama_configs_cannot_authorize_cpu_or_unpinned_models():
    from knowledge.config import EmbeddingConfig, LocalLLMConfig

    with pytest.raises(ValueError):
        LocalLLMConfig(model="synthetic", revision="a" * 64, gpu_layers=0)
    with pytest.raises(ValueError):
        EmbeddingConfig(provider="ollama", model="synthetic", revision="a" * 64, gpu_layers=0)
    with pytest.raises(ValueError):
        EmbeddingConfig(provider="ollama", model="synthetic", revision="latest")


def test_local_generation_refuses_cloud_before_any_request(monkeypatch):
    from knowledge.config import LocalLLMConfig
    from knowledge.local_ai import LocalAIUnavailable, generate

    monkeypatch.setenv("SYNTHETIC_OLLAMA_ENDPOINT", "https://example.invalid")
    model = LocalLLMConfig(model="synthetic", revision="a" * 64, endpoint_env="SYNTHETIC_OLLAMA_ENDPOINT")
    with pytest.raises(LocalAIUnavailable):
        generate(model, [], {"type": "object"})
