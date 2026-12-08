"""Receipt schema and the normalization rules shared by ground truth and predictions.

Every value that enters a `Receipt` -- from a dataset label or (later) from an LLM --
goes through the same validators, so the eval harness compares like with like.

Normalization rules
-------------------
company, address
    Collapse runs of whitespace (spaces, tabs, newlines) to one space and strip the ends.
    An empty result becomes None. Case and punctuation are kept as written.
date
    Parsed to a `datetime.date` by trying `DATE_FORMATS` in order; the first match wins.
    Day-first formats come before month-first ones because SROIE receipts are Malaysian
    (DD/MM/YYYY), so an ambiguous "05/02/2018" means 5 February. Surrounding brackets are
    stripped first. An empty string becomes None; anything unparseable is a validation error.
total
    Currency markers ("RM", "MYR", "$"), thousands separators and spaces are removed, the
    rest is parsed as a `Decimal` and rounded to 2 decimal places (half-up). Negative values
    are allowed because some receipts show them. Empty becomes None; garbage is an error.

`Receipt.to_comparable()` adds one comparison-only rule on top: text fields are upper-cased,
so "Aeon Co." and "AEON CO." count as the same answer.
"""

import datetime as dt
import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from pydantic import BaseModel, ConfigDict, field_validator

FIELD_NAMES = ("company", "date", "address", "total")

DATE_FORMATS = (
    # Year first: unambiguous.
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%Y%m%d",
    # Day first, numeric month.
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d.%m.%Y",
    "%d%m%Y",
    "%d/%m/%y",
    "%d-%m-%y",
    "%d.%m.%y",
    # Day first, month name ("05 MAR 2018", "15/APR/2017", "05-JAN-2017").
    "%d %b %Y",
    "%d %b %y",
    "%d/%b/%Y",
    "%d-%b-%Y",
    "%d %B %Y",
    # Month first: only reached when day-first fails (e.g. "12/28/2017").
    "%m/%d/%Y",
    "%m/%d/%y",
    "%b %d, %Y",
    "%B %d, %Y",
)

_CURRENCY_MARKERS = re.compile(r"RM|MYR|\$", flags=re.IGNORECASE)
_CENTS = Decimal("0.01")


def clean_text(value: str | None) -> str | None:
    """Collapse whitespace; return None for missing or blank text."""
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def parse_date(value: str | dt.date | None) -> dt.date | None:
    """Parse a receipt date string into a `date` (see module docstring for the rules)."""
    if isinstance(value, dt.datetime):
        return value.date()
    if value is None or isinstance(value, dt.date):
        return value
    text = clean_text(value)
    if text is None:
        return None
    text = text.strip("()[]")
    for fmt in DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date format: {value!r}")


def parse_total(value: str | int | float | Decimal | None) -> Decimal | None:
    """Parse a money amount like "RM 1,007.50" into Decimal("1007.50")."""
    if value is None:
        return None
    if isinstance(value, float):
        # Go through str() so 0.1 becomes Decimal("0.1"), not 0.1000000000000000055...
        value = str(value)
    if isinstance(value, str):
        text = _CURRENCY_MARKERS.sub("", value).replace(",", "").replace(" ", "")
        if not text:
            return None
        value = text
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"not a money amount: {value!r}") from None
    if not amount.is_finite():
        raise ValueError(f"not a money amount: {value!r}")
    return amount.quantize(_CENTS, rounding=ROUND_HALF_UP)


class Receipt(BaseModel):
    """The four key fields of a receipt. Every field is optional: a receipt may lack one,
    and a model may fail to find one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    company: str | None = None
    date: dt.date | None = None
    address: str | None = None
    total: Decimal | None = None

    @field_validator("company", "address", mode="before")
    @classmethod
    def _clean_text(cls, value: str | None) -> str | None:
        return clean_text(value)

    @field_validator("date", mode="before")
    @classmethod
    def _parse_date(cls, value: str | dt.date | None) -> dt.date | None:
        return parse_date(value)

    @field_validator("total", mode="before")
    @classmethod
    def _parse_total(cls, value: str | int | float | Decimal | None) -> Decimal | None:
        return parse_total(value)

    def to_comparable(self) -> dict[str, str | None]:
        """Canonical strings per field, for exact-match comparison in the eval harness.

        Example: {"company": "AEON CO. (M) BHD", "date": "2018-03-22",
                  "address": "...", "total": "5.90"}
        """
        return {
            "company": self.company.upper() if self.company else None,
            "date": self.date.isoformat() if self.date else None,
            "address": self.address.upper() if self.address else None,
            "total": str(self.total) if self.total is not None else None,
        }
