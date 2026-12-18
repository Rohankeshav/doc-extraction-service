import pytest

from docextract.grounding import SourceLine, ground_field
from docextract.ocr.base import OcrLine
from docextract.schema import Receipt


def lines(*items: tuple[str, float | None]) -> list[SourceLine]:
    return [
        SourceLine(page=0, line=OcrLine(text=text, box=(0, i * 10, 100, i * 10 + 8), confidence=c))
        for i, (text, c) in enumerate(items)
    ]


PAGE = lines(
    ("OJC MARKETING SDN BHD", 0.9),
    ("NO 2 & 4, JALAN BAYU 4,", 0.8),
    ("81750 MASAI, JOHOR", 0.6),
    ("SR", 0.99),
    ("Date : 15/01/2019 11:05", 0.7),
    ("TOTAL RM 1,007.50", 0.95),
)


def test_text_field_is_grounded_in_every_contained_line():
    receipt = Receipt(address="NO 2 & 4, JALAN BAYU 4, 81750 MASAI, JOHOR SR")
    grounded = ground_field("address", receipt, PAGE)
    # "SR" (a tax code on many receipts) is too short to count as a source.
    assert [s.line.text for s in grounded.sources] == [
        "NO 2 & 4, JALAN BAYU 4,",
        "81750 MASAI, JOHOR",
    ]
    assert grounded.confidence == pytest.approx(0.7)


def test_text_matching_ignores_case_and_spacing():
    grounded = ground_field("company", Receipt(company="ojc  marketing sdn bhd"), PAGE)
    assert grounded.confidence == pytest.approx(0.9)


def test_date_is_grounded_by_parsing_not_by_string_match():
    grounded = ground_field("date", Receipt(date="2019-01-15"), PAGE)
    assert [s.line.text for s in grounded.sources] == ["Date : 15/01/2019 11:05"]
    assert grounded.confidence == pytest.approx(0.7)


def test_total_ignores_thousands_separators():
    grounded = ground_field("total", Receipt(total="1007.5"), PAGE)
    assert [s.line.text for s in grounded.sources] == ["TOTAL RM 1,007.50"]


def test_value_not_in_document_has_zero_confidence():
    grounded = ground_field("total", Receipt(total="42.00"), PAGE)
    assert grounded.sources == []
    assert grounded.confidence == 0.0


def test_missing_value_has_zero_confidence():
    assert ground_field("company", Receipt(), PAGE).confidence == 0.0


def test_line_without_confidence_counts_as_certain():
    grounded = ground_field("total", Receipt(total="9.00"), lines(("TOTAL 9.00", None)))
    assert grounded.confidence == 1.0
