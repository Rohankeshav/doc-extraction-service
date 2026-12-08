import datetime as dt
from decimal import Decimal

import pytest
from pydantic import ValidationError

from docextract.schema import FIELD_NAMES, Receipt, clean_text, parse_date, parse_total


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  AEON   CO.\n(M) BHD ", "AEON CO. (M) BHD"),
        ("\t", None),
        ("", None),
        (None, None),
    ],
)
def test_clean_text(raw, expected):
    assert clean_text(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("25/12/2018", dt.date(2018, 12, 25)),
        ("05/02/2018", dt.date(2018, 2, 5)),  # ambiguous -> day first
        ("05-02-18", dt.date(2018, 2, 5)),
        ("9/3/2018", dt.date(2018, 3, 9)),
        ("11.02.18", dt.date(2018, 2, 11)),
        ("2018-03-23", dt.date(2018, 3, 23)),
        ("2018/02/22", dt.date(2018, 2, 22)),
        ("20180304", dt.date(2018, 3, 4)),
        ("25032018", dt.date(2018, 3, 25)),
        ("05 MAR 2018", dt.date(2018, 3, 5)),
        ("28 MAR 18", dt.date(2018, 3, 28)),
        ("15/APR/2017", dt.date(2017, 4, 15)),
        ("05-JAN-2017", dt.date(2017, 1, 5)),
        ("OCT 3, 2016", dt.date(2016, 10, 3)),
        ("12/28/2017", dt.date(2017, 12, 28)),  # day-first impossible -> month first
        ("(06/12/2016)", dt.date(2016, 12, 6)),
        (dt.date(2020, 1, 1), dt.date(2020, 1, 1)),
        (dt.datetime(2020, 1, 1, 13, 30), dt.date(2020, 1, 1)),
        ("  ", None),
        (None, None),
    ],
)
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw", ["yesterday", "32/13/2018", "2018"])
def test_parse_date_rejects_garbage(raw):
    with pytest.raises(ValueError, match="unrecognized date format"):
        parse_date(raw)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("9.00", Decimal("9.00")),
        ("RM367.10", Decimal("367.10")),
        ("RM 64.70", Decimal("64.70")),
        ("rm 5", Decimal("5.00")),
        ("$8.40", Decimal("8.40")),
        ("MYR 12.5", Decimal("12.50")),
        ("1,007.50", Decimal("1007.50")),
        ("-1.73", Decimal("-1.73")),
        ("2.005", Decimal("2.01")),  # half-up rounding to cents
        (12, Decimal("12.00")),
        (0.1, Decimal("0.10")),
        (Decimal("3.5"), Decimal("3.50")),
        ("", None),
        ("RM", None),
        (None, None),
    ],
)
def test_parse_total(raw, expected):
    result = parse_total(raw)
    assert result == expected
    if expected is not None:
        # Same digits, not just numerically equal: "9.00" must not come back as "9".
        assert str(result) == str(expected)


@pytest.mark.parametrize("raw", ["abc", "1.2.3", "NaN", "Infinity"])
def test_parse_total_rejects_garbage(raw):
    with pytest.raises(ValueError, match="not a money amount"):
        parse_total(raw)


def test_receipt_normalizes_all_fields():
    receipt = Receipt(
        company=" Book Ta .K   (Taman Daya) SDN BHD ",
        date="25/12/2018",
        address="NO.53, JALAN SAGU 18,\nTAMAN DAYA",
        total="RM 9",
    )
    assert receipt.company == "Book Ta .K (Taman Daya) SDN BHD"
    assert receipt.date == dt.date(2018, 12, 25)
    assert receipt.address == "NO.53, JALAN SAGU 18, TAMAN DAYA"
    assert receipt.total == Decimal("9.00")


def test_receipt_fields_are_optional():
    receipt = Receipt()
    assert receipt.to_comparable() == dict.fromkeys(FIELD_NAMES)


def test_receipt_invalid_values_raise_validation_error():
    with pytest.raises(ValidationError) as excinfo:
        Receipt(date="not a date", total="lots")
    failed_fields = {error["loc"][0] for error in excinfo.value.errors()}
    assert failed_fields == {"date", "total"}


def test_receipt_rejects_unknown_fields():
    with pytest.raises(ValidationError):
        Receipt(company="X", tax="1.00")


def test_receipt_is_immutable():
    receipt = Receipt(company="X")
    with pytest.raises(ValidationError):
        receipt.company = "Y"


def test_to_comparable_keys_match_field_names():
    assert tuple(Receipt().to_comparable()) == FIELD_NAMES


def test_ground_truth_and_prediction_compare_equal_after_normalization():
    ground_truth = Receipt(
        company="AEON CO. (M) BHD", date="22/03/2018", address="JLN JEJAKA", total="5.90"
    )
    prediction = Receipt(
        company="Aeon Co. (M) Bhd", date="2018-03-22", address=" jln  jejaka ", total="RM5.9"
    )
    assert ground_truth.to_comparable() == prediction.to_comparable()
    assert ground_truth.to_comparable() == {
        "company": "AEON CO. (M) BHD",
        "date": "2018-03-22",
        "address": "JLN JEJAKA",
        "total": "5.90",
    }


def test_round_trips_through_json():
    receipt = Receipt(company="X", date="05/02/2018", total="RM 1,007.50")
    restored = Receipt.model_validate_json(receipt.model_dump_json())
    assert restored == receipt
