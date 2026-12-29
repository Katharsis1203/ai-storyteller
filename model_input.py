"""Formatting tolerance shared by model response schemas."""
from typing import Annotated, TypeVar

from pydantic import BeforeValidator, ValidationInfo


class ModelError(Exception):
    pass


class InvalidModelOutput(ModelError):
    """Only response validation failures are eligible for reinterpretation."""


def _empty_if_null(value, info: ValidationInfo):
    if value is None and (info.context or {}).get("model_response"):
        return []
    return value


T = TypeVar("T")
# Opt in only for collections where omission already means no entries.
OptionalEntries = Annotated[list[T], BeforeValidator(_empty_if_null)]
