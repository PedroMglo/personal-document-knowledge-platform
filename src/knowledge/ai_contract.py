"""Validate structured outputs and ground them in their source text."""

from pdkp_ai.extraction_contracts import extraction_contract

from .ai_grounding import InvalidAIOutput, find_evidence, ground_extraction

SCHEMA, VALIDATOR = extraction_contract("home")


def validate_extraction(output: dict, **source):
    if not isinstance(output, dict) or list(VALIDATOR.iter_errors(output)):
        raise InvalidAIOutput("AI JSON schema validation failed")
    return ground_extraction(output, **source)


__all__ = ["InvalidAIOutput", "find_evidence", "validate_extraction"]
