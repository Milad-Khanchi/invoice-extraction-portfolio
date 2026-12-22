"""Parse untrusted model JSON into typed invoice candidates."""
from datetime import date
from decimal import Decimal
import json
import re
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

Number = Annotated[Decimal, Field(max_digits=18, decimal_places=6)]
Text = Annotated[str, Field(min_length=1)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Item(Record):
    description: Text | None
    quantity: Number | None
    unit_price: Number | None
    total: Number | None


class Invoice(Record):
    vendor_name: Text | None
    invoice_number: Text | None
    invoice_date: date | None
    due_date: date | None
    currency: Annotated[str, Field(pattern="^[A-Z]{3}$")] | None
    subtotal: Number | None
    tax_amount: Number | None
    total_amount: Number | None
    line_items: list[Item]

    @field_validator("invoice_date", "due_date", mode="before")
    @classmethod
    def iso_only(cls, value):
        if value is not None and not isinstance(value, date) and not re.fullmatch(
            r"\d{4}-\d\d-\d\d", str(value)
        ):
            raise ValueError("Expected ISO date")
        return value


def _unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def parse_object(answer: str) -> dict:
    # Accept one complete Markdown JSON block, never prose or multiple objects.
    block = re.fullmatch(r"```json[ \t]*\r?\n(.*?)\r?\n```", answer.strip(), re.DOTALL)
    if block:
        answer = block[1]
    raw = json.loads(answer, object_pairs_hook=_unique_keys, parse_float=Decimal)
    if not isinstance(raw, dict):
        raise ValueError("Expected one JSON object")
    return raw


def decode(answer: str) -> Invoice:
    return Invoice.model_validate(parse_object(answer))
