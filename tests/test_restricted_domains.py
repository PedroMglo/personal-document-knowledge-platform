"""Restricted document routes require a domain-specific approval policy."""

import pytest

from knowledge.config import Domain, Registry
from knowledge.paperless import Document, eligible


def private_config():
    data = Registry.load("config/domains.example.yaml").domains[0].model_dump()
    data.update(
        id="private_test",
        database="private_test",
        adapter="generic",
        sensitivity="restricted",
        allow_restricted=True,
    )
    data["route"].update(
        require_all_tags=["KB/PrivateTest", "Sensivel/Restrito"],
        deny_any_tags=["Rever/Indexacao"],
        approval_tag="Indexacao/PrivadaAprovada",
    )
    return data


def test_restricted_domain_requires_explicit_approval_policy():
    data = private_config()
    domain = Domain.model_validate(data)
    document = Document(
        1,
        "Synthetic",
        "Synthetic",
        frozenset({"KB/PrivateTest", "Sensivel/Restrito", "Indexacao/PrivadaAprovada"}),
        1,
        "",
        {},
    )
    assert eligible(document, domain)
    for field, value in [("allow_restricted", False), ("sensitivity", "unknown")]:
        with pytest.raises(ValueError):
            Domain.model_validate({**data, field: value})
    for missing in ["KB/PrivateTest", "Sensivel/Restrito", "Indexacao/PrivadaAprovada"]:
        assert not eligible(
            Document(1, "Synthetic", "Synthetic", document.tags - {missing}, 1, "", {}), domain
        )
    technical = Registry.load("config/domains.example.yaml").domains[0]
    assert not eligible(
        Document(
            1,
            "Synthetic",
            "Synthetic",
            frozenset({"KB/Casa", "Indexacao/Aprovada", "Sensivel/Restrito"}),
            1,
            "",
            {},
        ),
        technical,
    )
    data["route"]["approval_tag"] = "Indexacao/Aprovada"
    with pytest.raises(ValueError):
        Domain.model_validate(data)
