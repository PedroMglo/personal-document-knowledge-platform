"""Full schema validation plus the same pure grounding policy used by the PIF plugin."""

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from .ai_grounding import InvalidAIOutput, find_evidence, ground_extraction

SCHEMA_PATH = Path(__file__).resolve().parents[2] / "contracts/home-ai-extraction-v1.schema.json"
SCHEMA = json.loads(SCHEMA_PATH.read_text())
VALIDATOR = Draft202012Validator(SCHEMA)


def validate_extraction(output: dict, **source):
    if not isinstance(output, dict) or list(VALIDATOR.iter_errors(output)):
        raise InvalidAIOutput("AI JSON schema validation failed")
    return ground_extraction(output, **source)


__all__ = ["InvalidAIOutput", "find_evidence", "validate_extraction"]
