from types import SimpleNamespace

import pytest

from knowledge import answers


def service(text):
    domain = SimpleNamespace(adapter="generic", answer_model=SimpleNamespace())
    chunk = {"paperless_document_id": 7, "page": 1, "excerpt": text, "source": {"source_system": "paperless-ngx"}}
    return SimpleNamespace(domain=lambda key: domain, search=lambda *args, **kwargs: [chunk],
                           authorized_sources=lambda *args: ["authorized-source"])


@pytest.mark.parametrize("question", ["Qual é o número de série?", "Qual o n.º de série?", "Serial number?", "Qual o S/N?"])
def test_document_marker_cannot_be_used_as_serial(monkeypatch, question):
    monkeypatch.setattr(answers, "adapter", lambda name: SimpleNamespace(capabilities=lambda: []))

    def forbidden(*args):
        pytest.fail("Missing identifier evidence must abstain before generation")

    monkeypatch.setattr(answers, "generate", forbidden)
    result = answers.answer(service("Documento DOC-98765. Garantia de equipamento fotográfico."), "sample", question)
    assert result["status"] == "unknown" and result["citations"] == []
    assert result["inference"]["inference_calls"] == 0


@pytest.mark.parametrize("label", ["Número de série", "N.º de série", "Serial number", "Serial:", "S/N"])
def test_explicit_serial_label_allows_normal_grounded_generation(monkeypatch, label):
    monkeypatch.setattr(answers, "adapter", lambda name: SimpleNamespace(capabilities=lambda: []))
    calls = []

    def generate(*args):
        calls.append(True)
        return {"answer": "QTZ-42", "status": "documented", "citations": ["C1"]}, {"inference_calls": 1, "gpu_verified": True}

    monkeypatch.setattr(answers, "generate", generate)
    result = answers.answer(service(label + " QTZ-42"), "sample", "Qual o número de série?")
    assert calls == [True] and result["status"] == "documented"
    assert result["citations"][0]["paperless_document_id"] == 7


def test_other_document_questions_are_not_identifier_queries():
    assert answers.missing_identifier_evidence("Qual é a referência documentada?", [{"text": "Referência ABC-42"}]) is None
    assert answers.missing_identifier_evidence("Como funciona a comunicação serial?", [{"text": "Linha RS-485"}]) is None
