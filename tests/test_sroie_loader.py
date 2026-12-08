import datetime as dt
import json
import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from docextract.sroie import iter_split, load_split

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "sroie"


def test_loads_split_counts():
    assert len(load_split("train", FIXTURE_DIR)) == 2
    assert len(load_split("test", FIXTURE_DIR)) == 1


def test_record_fields_are_typed_and_normalized():
    record = load_split("train", FIXTURE_DIR)[0]

    assert record.id == "SYNTH0001"
    assert record.split == "train"
    assert record.image_path == FIXTURE_DIR / "train" / "images" / "SYNTH0001.jpg"
    assert record.image_path.exists()
    assert record.ocr_lines[0].text == "KEDAI RUNCIT CONTOH SDN BHD"
    assert record.ocr_lines[0].box == (40, 20, 380, 48)
    assert record.ocr_text.splitlines()[-1] == "TOTAL RM 1,007.50"

    assert record.raw_labels["total"] == "RM 1,007.50"
    assert record.ground_truth.total == Decimal("1007.50")
    assert record.ground_truth.date == dt.date(2018, 2, 5)
    assert record.ground_truth.address == "NO. 12, JALAN CONTOH 3, 50450 KUALA LUMPUR."


def test_missing_label_becomes_none():
    record = load_split("train", FIXTURE_DIR)[1]
    assert record.raw_labels["address"] is None
    assert record.ground_truth.address is None
    assert record.ground_truth.to_comparable()["date"] == "2018-03-24"


def test_test_split_record():
    (record,) = load_split("test", FIXTURE_DIR)
    assert record.split == "test"
    assert record.ground_truth.to_comparable() == {
        "company": "TOKO DEMO ENTERPRISE",
        "date": "2018-03-04",
        "address": "LOT 7, TAMAN DEMO, 81100 JOHOR BAHRU",
        "total": "99.90",
    }


def test_iter_split_is_lazy():
    records = iter_split("train", FIXTURE_DIR)
    assert next(records).id == "SYNTH0001"


def test_unknown_split_raises():
    with pytest.raises(ValueError, match="unknown split"):
        load_split("validation", FIXTURE_DIR)


def test_missing_data_dir_explains_how_to_download(tmp_path):
    with pytest.raises(FileNotFoundError, match="docextract-download-sroie"):
        load_split("train", tmp_path)


def test_missing_image_raises(tmp_path):
    shutil.copytree(FIXTURE_DIR, tmp_path / "sroie")
    (tmp_path / "sroie" / "train" / "images" / "SYNTH0002.jpg").unlink()
    with pytest.raises(FileNotFoundError, match="SYNTH0002.jpg"):
        load_split("train", tmp_path / "sroie")


def test_fixture_labels_are_valid_jsonl():
    for split in ("train", "test"):
        lines = (FIXTURE_DIR / split / "labels.jsonl").read_text().splitlines()
        assert all(json.loads(line)["id"].startswith("SYNTH") for line in lines)
