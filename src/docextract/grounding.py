"""Find where an extracted value came from in the OCR lines, and how sure we are of it.

An LLM returns values, not locations. To decide which fields a human should check,
we look the value up in the OCR output ("grounding" it):

- company, address: every OCR line whose text is contained in the value. An address
  usually spans several lines; each of them is a source.
- total: lines containing the amount, e.g. "9.00" in "TOTAL RM 9.00" (thousands
  separators are ignored, so "1,007.50" matches 1007.50).
- date: lines containing a date-shaped string that parses to the same date, so
  "25/12/2018" grounds 2018-12-25.

Field confidence = the mean OCR confidence of the source lines, or 0.0 when the value
is nowhere in the document (the model may have invented or reformatted it). A missing
value also has confidence 0.0. Both cases are flagged for human review.
"""

import datetime as dt
import re
from dataclasses import dataclass
from decimal import Decimal

from docextract.ocr.base import OcrLine
from docextract.schema import Receipt, clean_text, parse_date

_DATE_CANDIDATE = re.compile(
    r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{4}[/.-]?\d{1,2}[/.-]?\d{1,2}"
    r"|\d{1,2}[ /-][A-Za-z]{3,9}[ /-]\d{2,4}"
    r"|[A-Za-z]{3,9} \d{1,2}, \d{4}"
)
# Lines shorter than this are too generic to count as part of a company or address
# (a tax code like "SR" or a stray "4," would match almost any address).
_MIN_TEXT_LINE_LENGTH = 4


@dataclass(frozen=True)
class SourceLine:
    page: int  # 0-based page index
    line: OcrLine


@dataclass(frozen=True)
class GroundedField:
    sources: list[SourceLine]
    confidence: float


def _normalize(text: str) -> str:
    return " ".join(text.upper().split())


def _text_sources(value: str, lines: list[SourceLine]) -> list[SourceLine]:
    target = _normalize(value)
    return [
        source
        for source in lines
        if len(_normalize(source.line.text)) >= _MIN_TEXT_LINE_LENGTH
        and _normalize(source.line.text) in target
    ]


def _total_sources(value: Decimal, lines: list[SourceLine]) -> list[SourceLine]:
    amount = f"{value:.2f}"
    return [source for source in lines if amount in source.line.text.replace(",", "")]


def _date_sources(value: dt.date, lines: list[SourceLine]) -> list[SourceLine]:
    found = []
    for source in lines:
        for match in _DATE_CANDIDATE.finditer(source.line.text):
            try:
                if parse_date(match.group()) == value:
                    found.append(source)
                    break
            except ValueError:
                continue
    return found


def ground_field(field: str, receipt: Receipt, lines: list[SourceLine]) -> GroundedField:
    value = getattr(receipt, field)
    if value is None:
        return GroundedField(sources=[], confidence=0.0)
    if field == "total":
        sources = _total_sources(value, lines)
    elif field == "date":
        sources = _date_sources(value, lines)
    else:
        sources = _text_sources(clean_text(value) or "", lines)
    if not sources:
        return GroundedField(sources=[], confidence=0.0)
    confidences = [s.line.confidence if s.line.confidence is not None else 1.0 for s in sources]
    return GroundedField(sources=sources, confidence=sum(confidences) / len(confidences))
