"""Data contracts for an extracted insurance estimate.

Every number the model returns has to pass through these models before the
rest of the pipeline will touch it. Money is Decimal, never float.
"""
from __future__ import annotations

import copy
import re
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Annotated, Any, Optional

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, field_validator

_MONEY_JUNK = re.compile(r"[\s$,]")


def _parse_number(value: Any) -> Any:
    """Accept '1,234.56', '$1,234.56' and '(12.00)' the way estimates print them."""
    if isinstance(value, str):
        text = _MONEY_JUNK.sub("", value)
        negative = text.startswith("(") and text.endswith(")")
        text = text.strip("()")
        if text.startswith("<") and text.endswith(">"):  # Xactimate prints <12.00>
            negative, text = True, text[1:-1]
        try:
            number = Decimal(text)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {value!r}") from exc
        return -number if negative else number
    if isinstance(value, float):
        return Decimal(str(value))
    return value


Number = Annotated[Decimal, BeforeValidator(_parse_number)]


class Severity(str, Enum):
    error = "error"
    warning = "warning"
    info = "info"


class Flag(BaseModel):
    """Something a person has to look at before the document goes anywhere."""

    code: str
    severity: Severity
    message: str
    page: Optional[int] = None
    line_number: Optional[int] = None


class Header(BaseModel):
    model_config = ConfigDict(extra="forbid")

    carrier: Optional[str] = None
    insured_name: Optional[str] = None
    claim_number: Optional[str] = None
    policy_number: Optional[str] = None
    date_of_loss: Optional[str] = Field(
        None, description="Date of loss exactly as printed, e.g. 4/12/2026"
    )
    type_of_loss: Optional[str] = None
    price_list: Optional[str] = None


class LineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    line_number: Optional[int] = Field(None, ge=1)
    section: Optional[str] = Field(None, description="Room or area heading the line sits under")
    description: str = Field(min_length=3)
    quantity: Number = Field(gt=0)
    unit: str = Field(description="Unit of measure as printed: SQ, LF, SF, EA, HR ...")
    unit_price: Number = Field(ge=0)
    tax: Number = Field(default=Decimal("0"), ge=0)
    rcv: Number = Field(ge=0, description="Replacement cost value for the line")
    depreciation: Number = Field(default=Decimal("0"), ge=0)
    acv: Number = Field(ge=0, description="Actual cash value for the line")

    @field_validator("unit")
    @classmethod
    def _clean_unit(cls, value: str) -> str:
        unit = value.strip().upper()
        if not unit or len(unit) > 6 or not unit.isalpha():
            raise ValueError(f"unit of measure looks wrong: {value!r}")
        return unit

    @field_validator("description")
    @classmethod
    def _clean_description(cls, value: str) -> str:
        return " ".join(value.split())


class Totals(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rcv_total: Optional[Number] = None
    depreciation_total: Optional[Number] = None
    acv_total: Optional[Number] = None
    deductible: Optional[Number] = None
    net_claim: Optional[Number] = None


class PageExtraction(BaseModel):
    """What the model must return for one page. Nothing else is accepted."""

    model_config = ConfigDict(extra="forbid")

    header: Optional[Header] = Field(None, description="Only fields printed on this page")
    line_items: list[LineItem] = Field(default_factory=list)
    totals: Optional[Totals] = Field(None, description="Only if this page prints estimate totals")
    unreadable: bool = Field(
        False, description="True if the page cannot be read well enough to trust"
    )
    notes: Optional[str] = Field(None, description="Anything ambiguous, in one or two sentences")


class ExtractedLine(LineItem):
    page: int = Field(ge=1)


class Estimate(BaseModel):
    source_file: str
    page_count: int
    model_used: str
    header: Header = Field(default_factory=Header)
    line_items: list[ExtractedLine] = Field(default_factory=list)
    totals: Totals = Field(default_factory=Totals)
    failed_pages: list[int] = Field(default_factory=list)
    flags: list[Flag] = Field(default_factory=list)
    needs_review: bool = True


def inline_refs(schema: dict[str, Any]) -> dict[str, Any]:
    """Flatten $defs/$ref so the schema is one self-contained object."""
    schema = copy.deepcopy(schema)
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].rsplit("/", 1)[-1]
                merged = {**resolve(copy.deepcopy(defs[name])), **{k: v for k, v in node.items() if k != "$ref"}}
                return merged
            return {key: resolve(value) for key, value in node.items()}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    return resolve(schema)


def page_tool_schema() -> dict[str, Any]:
    return inline_refs(PageExtraction.model_json_schema())
