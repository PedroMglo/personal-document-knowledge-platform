"""Use the same extraction schema in the application and the Airflow bundle."""

import json
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMAS = {"home": "home-ai-extraction-v1.schema.json", "personal": "document-ai-extraction-v1.schema.json"}


@cache
def extraction_contract(domain: str):
    schema = json.loads(Path(__file__).with_name(SCHEMAS[domain]).read_text())
    Draft202012Validator.check_schema(schema)
    return schema, Draft202012Validator(schema)
