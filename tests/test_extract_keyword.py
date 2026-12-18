import datetime as dt
from decimal import Decimal

from docextract.extract.keyword import (
    KeywordExtractor,
    find_address,
    find_company,
    find_date,
    find_total,
)

RECEIPT = """\
TAN WOON YANN
OJC MARKETING SDN BHD
(538358-H)
NO 2 & 4, JALAN BAYU 4,
BANDAR SERI ALAM,
81750 MASAI, JOHOR
TEL:07-388 2218
DATE : 15/01/2019 11:05:16 AM
ITEM 1 193.00
TOTAL QTY 1
SUB TOTAL 180.00
TOTAL INCLUSIVE GST: 193.00
CASH 200.00
"""


def test_extracts_all_four_fields():
    receipt = KeywordExtractor().extract(RECEIPT).receipt
    assert receipt.company == "OJC MARKETING SDN BHD"
    assert receipt.address == "NO 2 & 4, JALAN BAYU 4, BANDAR SERI ALAM, 81750 MASAI, JOHOR"
    assert receipt.date == dt.date(2019, 1, 15)
    assert receipt.total == Decimal("193.00")


def test_empty_text_gives_an_empty_receipt():
    extraction = KeywordExtractor().extract("")
    assert extraction.error is None
    assert extraction.receipt.to_comparable() == dict.fromkeys(extraction.receipt.to_comparable())


def test_company_needs_a_shop_hint():
    assert find_company(["TAN WOON YANN", "THANK YOU"]) is None
    assert find_company(["TAN WOON YANN", "SAMPLE TRADING"]) == 1


def test_address_skips_registration_numbers_and_stops_at_phone():
    lines = ["SHOP SDN BHD", "(123456-X)", "LOT 1, JALAN A", "TEL: 03-1234"]
    assert find_address(lines, 0) == "LOT 1, JALAN A"
    assert find_address(lines, None) is None


def test_date_formats():
    assert find_date(["24 MAY 2018 13:02"]) == dt.date(2018, 5, 24)
    assert find_date(["INV 123", "2018-03-23"]) == dt.date(2018, 3, 23)
    assert find_date(["NO DATE HERE"]) is None


def test_total_takes_amount_from_next_line_and_ignores_quantity_lines():
    assert find_total(["TOTAL QTY 3.00", "TOTAL", "RM 1,007.50"]) == "1,007.50"
    assert find_total(["CASH 50.00"]) is None
