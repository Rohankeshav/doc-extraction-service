"""A rules-based extractor: no model, no API key, no cost.

It exists for three reasons:

1. A baseline. "Claude scores 90%" means more next to "simple rules score X%".
2. Running the API locally (and in CI) without an Anthropic key.
3. Load testing the service without paying for, or being rate-limited by, LLM calls.

The rules are deliberately short. They were written by reading the dev split.
"""

import datetime as dt
import re

from docextract.extract.base import Extraction
from docextract.schema import Receipt, parse_date

# A shop name usually carries a legal suffix or says what kind of shop it is.
_COMPANY_HINT = re.compile(
    r"\b(SDN|BHD|S/B|ENTERPRISE|TRADING|RESTORAN|RESTAURANT|STORE|MART|SHOP|STATIONERY)\b",
    re.IGNORECASE,
)
# Lines that end the address block at the top of a receipt.
_ADDRESS_STOP = re.compile(
    r"\b(TEL|FAX|GST|REG|INVOICE|RECEIPT|DATE|EMAIL|CASH|DOC)\b", re.IGNORECASE
)
_REGISTRATION_NUMBER = re.compile(r"^\(?[\w\s.:-]*\d{4,}[\w\s-]*\)?$")
_DATE_CANDIDATE = re.compile(
    r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"  # 25/12/2018, 05-02-18
    r"|\d{4}[/.-]\d{1,2}[/.-]\d{1,2}"  # 2018-03-23
    r"|\d{1,2}[ /-][A-Za-z]{3}[ /-]\d{2,4}"  # 24 MAY 2018, 15/APR/2017
)
_AMOUNT = re.compile(r"-?\d[\d,]*\.\d{2}\b")
_TOTAL_LINE = re.compile(r"TOTAL", re.IGNORECASE)
_NOT_A_TOTAL = re.compile(r"QTY|QUANTITY|ITEM|SUB\s*TOTAL|DISCOUNT|SAVING", re.IGNORECASE)
_MAX_ADDRESS_LINES = 4


class KeywordExtractor:
    name = "keyword-rules"

    def extract(self, text: str) -> Extraction:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        company_index = find_company(lines)
        receipt = Receipt(
            company=lines[company_index] if company_index is not None else None,
            date=find_date(lines),
            address=find_address(lines, company_index),
            total=find_total(lines),
        )
        return Extraction(receipt=receipt)


def find_company(lines: list[str]) -> int | None:
    """Index of the first line that looks like a shop name."""
    for index, line in enumerate(lines):
        if _COMPANY_HINT.search(line):
            return index
    return None


def find_address(lines: list[str], company_index: int | None) -> str | None:
    """The lines right after the company name, up to the first phone/tax/date line."""
    if company_index is None:
        return None
    parts = []
    for line in lines[company_index + 1 :]:
        if _ADDRESS_STOP.search(line) or len(parts) == _MAX_ADDRESS_LINES:
            break
        if _REGISTRATION_NUMBER.match(line):
            continue
        parts.append(line)
    return " ".join(parts) or None


def find_date(lines: list[str]) -> dt.date | None:
    """The first date-shaped string that `parse_date` accepts."""
    for line in lines:
        for match in _DATE_CANDIDATE.finditer(line):
            try:
                return parse_date(match.group())
            except ValueError:
                continue
    return None


def find_total(lines: list[str]) -> str | None:
    """The largest amount on a line mentioning TOTAL, or on the line right after it
    (many receipts print the label and the amount on separate lines)."""
    amounts = []
    for index, line in enumerate(lines):
        if not _TOTAL_LINE.search(line) or _NOT_A_TOTAL.search(line):
            continue
        found = _AMOUNT.findall(line)
        if not found and index + 1 < len(lines):
            found = _AMOUNT.findall(lines[index + 1])
        amounts.extend(found)
    if not amounts:
        return None
    return max(amounts, key=lambda amount: float(amount.replace(",", "")))
