"""Formatting tolerance shared by model response schemas."""
from typing import Annotated, TypeVar

from pydantic import BeforeValidator, ValidationError, ValidationInfo


class ModelError(Exception):
    pass


class InvalidModelOutput(ModelError):
    """Only response validation failures are eligible for reinterpretation."""


def parse_response(stage, content, schema):
    """Apply model-only compatibility rules after transport has verified a complete reply."""
    try:
        return schema.model_validate_json(content, strict=True, context={"model_response": True})
    except ValidationError as exc:
        # The interpreter uses the cause to request a correction without quoting raw output.
        raise InvalidModelOutput(f"Invalid {stage} response. Your save is unchanged.") from exc


def _empty_if_null(value, info: ValidationInfo):
    if value is None and (info.context or {}).get("model_response"):
        return []
    return value


T = TypeVar("T")
# Opt in only for collections where omission already means no entries.
OptionalEntries = Annotated[list[T], BeforeValidator(_empty_if_null)]
