"""Rule-based scorers. Pure functions: the same output always gets the same verdict."""

import json
import re
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from prompt_puzzle.scoring.text import normalize

MAX_REASON_CHARS = 200


class _Rule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)


class ExactRule(_Rule):
    """Equal after trimming surrounding whitespace."""

    type: Literal["exact"]
    expected: str


class NormalizedRule(_Rule):
    """Equal to any of the expected answers after normalize()."""

    type: Literal["normalized"]
    expected: Annotated[list[str], Field(min_length=1, max_length=10)]


class RegexRule(_Rule):
    """The whole trimmed output matches the pattern."""

    type: Literal["regex"]
    pattern: Annotated[str, Field(min_length=1, max_length=200)]

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, pattern: str) -> str:
        try:
            re.compile(pattern)
        except re.error as error:
            raise ValueError(f"invalid pattern: {error.msg}") from None
        return pattern


class JsonSchemaRule(_Rule):
    """The trimmed output is JSON that validates against the schema."""

    type: Literal["json_schema"]
    json_schema: Annotated[dict[str, Any], Field(alias="schema")]

    @model_validator(mode="after")
    def _schema_is_valid(self) -> Self:
        try:
            Draft202012Validator.check_schema(self.json_schema)
        except SchemaError as error:
            raise ValueError(f"invalid JSON Schema: {error.message}") from None
        return self


class WordCountRule(_Rule):
    """Exactly this many whitespace-separated words."""

    type: Literal["word_count"]
    count: Annotated[int, Field(ge=1, le=50)]


Rule = Annotated[
    ExactRule | NormalizedRule | RegexRule | JsonSchemaRule | WordCountRule,
    Field(discriminator="type"),
]


@dataclass(frozen=True)
class Verdict:
    passed: bool
    # Stable code for the UI to translate; `reason` is an English explanation.
    code: str
    reason: str


PASSED = Verdict(passed=True, code="passed", reason="The output meets the condition.")


def check(rule: Rule, output: str) -> Verdict:
    trimmed = output.strip()
    match rule:
        case ExactRule(expected=expected):
            if trimmed == expected:
                return PASSED
            return Verdict(False, "mismatch", "The output is not the expected text.")
        case NormalizedRule(expected=expected):
            if normalize(trimmed) in {normalize(answer) for answer in expected}:
                return PASSED
            return Verdict(False, "mismatch", "The output is not one of the expected answers.")
        case RegexRule(pattern=pattern):
            if re.fullmatch(pattern, trimmed):
                return PASSED
            return Verdict(False, "pattern_mismatch", "The output does not have the required form.")
        case JsonSchemaRule(json_schema=schema):
            return _check_json(schema, trimmed)
        case WordCountRule(count=count):
            words = len(trimmed.split())
            if words == count:
                return PASSED
            return Verdict(False, "word_count", f"The output has {words} words, not {count}.")


def _check_json(schema: dict[str, Any], text: str) -> Verdict:
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return Verdict(False, "not_json", "The output is not valid JSON (code fences count).")
    error = next(iter(Draft202012Validator(schema).iter_errors(value)), None)
    if error is None:
        return PASSED
    return Verdict(False, "schema_mismatch", error.message[:MAX_REASON_CHARS])
