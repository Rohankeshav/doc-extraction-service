import json
from pathlib import Path

import pytest
from PIL import Image

from docextract.extract.base import Extraction
from docextract.extract.claude import AuthenticationFailed
from docextract.extract.evaluate import (
    FieldScore,
    carve_dev,
    dataset_texts,
    evaluate,
    load_ocr_texts,
    ocr_texts_for_records,
    records_for_split,
    score_receipt,
)
from docextract.ocr import OcrLine
from docextract.schema import Receipt
from docextract.sroie import SroieRecord, load_split

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "sroie"


def stub(receipt_id: str) -> SroieRecord:
    return SroieRecord(
        id=receipt_id,
        split="train",
        image_path=Path("unused.jpg"),
        ocr_lines=[],
        raw_labels={},
        ground_truth=Receipt(),
    )


def test_field_score_ignores_true_negatives_and_counts_a_wrong_value_twice():
    score = FieldScore()
    score.observe("AEON", "AEON")  # true positive
    score.observe(None, None)  # true negative, ignored
    score.observe(None, "AEON")  # miss
    score.observe("OTHER", None)  # invented
    score.observe("9.00", "8.00")  # wrong value: both a false positive and a false negative
    assert (score.tp, score.fp, score.fn) == (1, 2, 2)
    assert score.precision == pytest.approx(1 / 3)
    assert score.recall == pytest.approx(1 / 3)


def test_score_receipt_compares_normalized_values():
    predicted = Receipt(company="aeon co.", date="22/03/2018", total="RM 5.9")
    gold = Receipt(company="AEON CO.", date="2018-03-22", address="Jalan 1", total="5.90")

    scores = score_receipt(predicted, gold)

    assert (scores["company"].tp, scores["date"].tp, scores["total"].tp) == (1, 1, 1)
    assert (scores["address"].tp, scores["address"].fn) == (0, 1)


def test_carve_dev_takes_every_fifth_sorted_id():
    records = [stub("b"), stub("a"), stub("c"), stub("d"), stub("e")]

    dev, rest = carve_dev(records, stride=2)

    assert [record.id for record in dev] == ["a", "c", "e"]
    assert [record.id for record in rest] == ["b", "d"]


def test_records_for_split_carves_dev_from_the_fixture_train_split():
    dev = records_for_split("dev", FIXTURE_DIR)
    test = records_for_split("test", FIXTURE_DIR)

    # Sorted fixture ids: SYNTH0001 (dev), SYNTH0002 (rest).
    assert [record.id for record in dev] == ["SYNTH0001"]
    assert [record.id for record in test] == ["SYNTH0003"]
    with pytest.raises(ValueError):
        records_for_split("train", FIXTURE_DIR)


class Scripted:
    """Returns a fixed extraction per receipt text. No network."""

    name = "scripted"

    def __init__(self) -> None:
        self.seen: list[str] = []

    def extract(self, text: str) -> Extraction:
        self.seen.append(text)
        if "SAMPLE BAKERY" in text:
            # Raw strings, so the test also checks that scoring normalizes them.
            return Extraction(Receipt(company="sample bakery", date="24 MAR 18", total="$8.20"))
        if "KEDAI" in text:
            return Extraction(receipt=None, error="ValidationError: bad date")
        raise AssertionError(text)


def test_evaluate_scores_fields_and_writes_only_the_errors(tmp_path):
    records = load_split("train", FIXTURE_DIR)
    errors_path = tmp_path / "errors.jsonl"
    extractor = Scripted()

    metrics = evaluate(
        extractor, records, dataset_texts(records), errors_path=errors_path, workers=2
    )

    assert metrics["receipts"] == 2
    assert metrics["invalid_outputs"] == 1
    assert metrics["extractor"] == "scripted"
    # SYNTH0002 matches on company, date and total. SYNTH0001 is a total miss (4 fields).
    assert metrics["overall"]["tp"] == 3
    assert metrics["overall"]["fp"] == 0
    assert metrics["overall"]["fn"] == 4
    assert metrics["overall"]["f1"] == pytest.approx(0.6)
    assert metrics["per_field"]["company"] == {
        "tp": 1,
        "fp": 0,
        "fn": 1,
        "precision": 1.0,
        "recall": 0.5,
        "f1": 0.6667,
    }
    assert extractor.seen[0] == records[0].ocr_text

    rows = [json.loads(line) for line in errors_path.read_text().splitlines()]
    assert [row["id"] for row in rows] == ["SYNTH0001"]
    assert rows[0]["error"] == "ValidationError: bad date"
    assert rows[0]["prediction"]["total"] is None
    assert rows[0]["ground_truth"]["total"] == "1007.50"
    assert rows[0]["fields"]["total"] == "missing"


def test_evaluate_uses_the_supplied_text(tmp_path):
    records = load_split("train", FIXTURE_DIR)
    texts = {record.id: "TOTAL 1.00" for record in records}

    class Capture:
        name = "capture"

        def extract(self, text: str) -> Extraction:
            assert text == "TOTAL 1.00"
            return Extraction(Receipt())

    metrics = evaluate(Capture(), records, texts, errors_path=tmp_path / "errors.jsonl")
    assert metrics["mismatched_receipts"] == 2


def test_evaluate_stops_when_the_api_key_is_rejected():
    records = load_split("train", FIXTURE_DIR)

    class Reject:
        name = "reject"
        calls = 0

        def extract(self, text: str) -> Extraction:
            Reject.calls += 1
            raise AuthenticationFailed("Anthropic rejected the API key.")

    with pytest.raises(AuthenticationFailed):
        evaluate(Reject(), records, dataset_texts(records), workers=4)
    assert Reject.calls == 1


def test_missing_text_is_an_error():
    records = load_split("test", FIXTURE_DIR)
    with pytest.raises(KeyError):
        evaluate(Scripted(), records, texts={})


class EchoEngine:
    name = "echo"

    def __init__(self) -> None:
        self.lines_by_image = {
            record.image_path.name: record.ocr_lines for record in load_split("train", FIXTURE_DIR)
        }

    def read(self, image: Image.Image) -> list[OcrLine]:
        return self.lines_by_image[Path(image.filename).name]


def test_ocr_cache_is_built_when_missing_and_reused(tmp_path):
    records = load_split("train", FIXTURE_DIR)
    cache_dir = tmp_path / "ocr"

    texts = ocr_texts_for_records(records, FIXTURE_DIR, cache_dir, engine=EchoEngine())

    assert "KEDAI RUNCIT" in texts["SYNTH0001"]
    cache_path = cache_dir / "tesseract-train.jsonl"
    assert load_ocr_texts(cache_path)["SYNTH0002"].startswith("SAMPLE BAKERY")

    class Boom:
        name = "boom"

        def read(self, image: Image.Image) -> list[OcrLine]:
            raise AssertionError("cache should have been reused")

    again = ocr_texts_for_records(records, FIXTURE_DIR, cache_dir, engine=Boom())
    assert again == texts


def test_partial_ocr_cache_is_rebuilt(tmp_path):
    records = load_split("train", FIXTURE_DIR)
    cache_dir = tmp_path / "ocr"
    cache_path = cache_dir / "tesseract-train.jsonl"
    cache_path.parent.mkdir()
    cache_path.write_text(json.dumps({"id": "OTHER", "lines": [{"text": "nope"}]}) + "\n")

    texts = ocr_texts_for_records(records, FIXTURE_DIR, cache_dir, engine=EchoEngine())

    assert set(texts) == {"SYNTH0001", "SYNTH0002"}
    assert "OTHER" not in load_ocr_texts(cache_path)
