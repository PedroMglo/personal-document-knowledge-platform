"""Narrow, operator-only Paperless taxonomy setup over the public API."""

from .paperless import Paperless


def taxonomy(client: Paperless, owner_id: int, domain_tags: list[str], apply=False, *, archive_generation=None):
    if archive_generation not in {None, "auto", "always", "never"}:
        raise ValueError("Unknown reviewed Paperless archive policy")
    desired_tags = sorted(set(domain_tags) | {"Rever/Indexacao", "Indexacao/Aprovada", "Sensivel/Restrito"})
    plan = {
        "tags": desired_tags,
        "document_types": ["Manual", "Garantia", "Fatura", "Planta", "Contrato"],
        "custom_fields": {
            "Fabricante": "string",
            "Modelo": "string",
            "Divisao": "string",
            "Equipamento UUID": "string",
        },
        "workflow": {
            "name": "PDKP - Review incoming",
            "trigger": "Document Added",
            "owner_id": owner_id,
            "assign_review_tag": True,
        },
        "apply": apply,
        "native_ai_enabled": False,
        "archive_file_generation": archive_generation,
    }
    if not apply:
        return plan
    tag_ids = {t["name"]: t["id"] for t in client.objects("tags")}
    for name in desired_tags:
        if name not in tag_ids:
            tag_ids[name] = client.request(
                "POST", "api/tags/", json={"name": name, "owner": None, "matching_algorithm": 0}
            )["id"]
    types = {t["name"] for t in client.objects("document_types")}
    for name in plan["document_types"]:
        if name not in types:
            client.request(
                "POST", "api/document_types/", json={"name": name, "owner": None, "matching_algorithm": 0}
            )
    fields = {t["name"] for t in client.objects("custom_fields")}
    for name, data_type in plan["custom_fields"].items():
        if name not in fields:
            client.request("POST", "api/custom_fields/", json={"name": name, "data_type": data_type})
    workflows = client.objects("workflows")
    if not any(w["name"] == plan["workflow"]["name"] for w in workflows):
        client.request(
            "POST",
            "api/workflows/",
            json={
                "name": plan["workflow"]["name"],
                "order": 0,
                "enabled": True,
                "triggers": [{"type": 2, "matching_algorithm": 0}],
                "actions": [
                    {"type": 1, "assign_tags": [tag_ids["Rever/Indexacao"]], "assign_owner": owner_id}
                ],
            },
        )
    # Keep the archive's optional second vector/RAG index explicitly disabled.
    # Our pgvector domains own knowledge retrieval; this avoids duplicate indices.
    configurations = client.request("GET", "api/config/")
    if isinstance(configurations, dict):
        configurations = configurations.get("results", [])
    for configuration in configurations or []:
        changes = {}
        if configuration.get("ai_enabled") is not False:
            changes["ai_enabled"] = False
        if archive_generation is not None and configuration.get("archive_file_generation") != archive_generation:
            changes["archive_file_generation"] = archive_generation
        if changes:
            client.request("PATCH", f"api/config/{configuration['id']}/", json=changes)
    return plan
