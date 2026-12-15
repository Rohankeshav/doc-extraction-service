import json
from pathlib import Path

import pytest
from PIL import Image

from docextract.ocr import OcrLine
from docextract.ocr.evaluate import WordCounts, compare_words, evaluate, fields_present
from docextract.sroie import load_split

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "sroie"


def line(text: str) -> OcrLine:
    return OcrLine(text=text, box=(0, 0, 1, 1))


def test_compare_words_counts_repeated_words_and_ignores_case_and_order():
    counts = compare_words("total 9.00 TOTAL extra", "TOTAL\nTOTAL 9.00 RM")
    assert counts == WordCounts(matched=3, predicted=4, reference=4)
    assert counts.precision == pytest.approx(0.75)
    assert counts.recall == pytest.approx(0.75)
    assert counts.f1 == pytest.approx(0.75)


def test_word_counts_handle_empty_text():
    counts = compare_words("", "")
    assert (counts.precision, counts.recall, counts.f1) == (0.0, 0.0, 0.0)


def test_word_counts_add_micro_averages():
    total = WordCounts()
    total.add(WordCounts(matched=1, predicted=1, reference=1))
    total.add(WordCounts(matched=0, predicted=1, reference=3))
    assert total.precision == pytest.approx(0.5)
    assert total.recall == pytest.approx(0.25)


def test_fields_present_matches_across_lines_and_skips_missing_labels():
    lines = [line("Sample Bakery"), line("NO. 1, JALAN A,"), line("KLANG"), line("TOTAL RM 8.20")]
    labels = {
        "company": "SAMPLE BAKERY",
        "date": "24/03/2018",
        "address": "NO. 1, JALAN A, KLANG",
        "total": None,
    }
    assert fields_present(lines, labels) == {"company": True, "date": False, "address": True}


class EchoEngine:
    """Returns the dataset's own OCR lines for the image, so results are fully predictable."""

    name = "echo"

    def __init__(self) -> None:
        self.lines_by_image = {
            r.image_path.name: r.ocr_lines for r in load_split("train", FIXTURE_DIR)
        }

    def read(self, image: Image.Image) -> list[OcrLine]:
        return self.lines_by_image[Path(image.filename).name]


def test_evaluate_on_fixture_with_perfect_engine(tmp_path):
    output = tmp_path / "ocr" / "train.jsonl"

    metrics = evaluate(EchoEngine(), "train", FIXTURE_DIR, output_path=output)

    assert metrics["receipts"] == 2
    assert metrics["engine"] == "echo"
    assert metrics["word_f1"] == 1.0
    for rates in metrics["field_presence"].values():
        assert rates["ours"] == rates["dataset_ocr"]
    saved = [json.loads(row) for row in output.read_text().splitlines()]
    assert [row["id"] for row in saved] == ["SYNTH0001", "SYNTH0002"]
    assert saved[0]["lines"][0]["text"] == "KEDAI RUNCIT CONTOH SDN BHD"


def test_evaluate_respects_limit():
    assert evaluate(EchoEngine(), "train", FIXTURE_DIR, limit=1)["receipts"] == 1
