"""Measure OCR quality on SROIE, before any LLM is involved.

Two questions, two metrics:

1. "Did we read the same words as the reference OCR?"  -> word precision / recall / F1.
   Each receipt's text is upper-cased and split on whitespace into a bag (multiset) of
   words. A word counts as matched as many times as it appears in both bags. Word order
   is ignored on purpose: Tesseract and the dataset OCR split receipts into lines
   differently (e.g. "TOTAL ... 9.00" on one line vs two), and that should not count as
   a reading error. Counts are summed over all receipts before dividing (micro-average).

2. "Is the answer even in the text?"  -> field presence rate.
   For each label (company, date, address, total), check whether the label text appears
   verbatim (upper-cased, whitespace collapsed) in the OCR text. If OCR never produced
   "9.00", no LLM can extract it; this is the ceiling the M3 extractor works under.
   We compute it for both the dataset's OCR and ours.

Usage:
    uv run docextract-ocr-eval --split train --limit 50
"""

import argparse
import json
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from docextract.ocr.base import OcrEngine, OcrLine
from docextract.ocr.tesseract import TesseractEngine
from docextract.schema import FIELD_NAMES
from docextract.sroie.loader import DEFAULT_DATA_DIR, SPLITS, iter_split


def normalize_for_matching(text: str) -> str:
    return " ".join(text.upper().split())


@dataclass
class WordCounts:
    matched: int = 0
    predicted: int = 0
    reference: int = 0

    def add(self, other: "WordCounts") -> None:
        self.matched += other.matched
        self.predicted += other.predicted
        self.reference += other.reference

    @property
    def precision(self) -> float:
        return self.matched / self.predicted if self.predicted else 0.0

    @property
    def recall(self) -> float:
        return self.matched / self.reference if self.reference else 0.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0


def compare_words(predicted_text: str, reference_text: str) -> WordCounts:
    predicted = Counter(normalize_for_matching(predicted_text).split())
    reference = Counter(normalize_for_matching(reference_text).split())
    return WordCounts(
        matched=sum((predicted & reference).values()),  # & keeps the smaller count per word
        predicted=sum(predicted.values()),
        reference=sum(reference.values()),
    )


def fields_present(lines: list[OcrLine], labels: dict[str, str | None]) -> dict[str, bool]:
    """For each non-empty label, is its text found in the OCR output? Missing labels are skipped."""
    # Join with spaces, not newlines: addresses usually span several lines.
    text = normalize_for_matching(" ".join(line.text for line in lines))
    return {
        field: normalize_for_matching(labels[field]) in text
        for field in FIELD_NAMES
        if labels.get(field) and labels[field].strip()
    }


@dataclass
class PresenceCounts:
    found: Counter
    total: Counter

    def add(self, present: dict[str, bool]) -> None:
        for field, is_found in present.items():
            self.total[field] += 1
            self.found[field] += is_found

    def rate(self, field: str) -> float:
        return self.found[field] / self.total[field] if self.total[field] else 0.0


def evaluate(
    engine: OcrEngine,
    split: str,
    data_dir: Path = DEFAULT_DATA_DIR,
    limit: int | None = None,
    output_path: Path | None = None,
) -> dict:
    """Run `engine` over a SROIE split and return the metrics (also printed by `main`).

    If `output_path` is given, every receipt's OCR lines are saved there as JSONL so later
    milestones can reuse them without re-running OCR.
    """
    words = WordCounts()
    ours = PresenceCounts(Counter(), Counter())
    dataset = PresenceCounts(Counter(), Counter())
    seconds = 0.0
    count = 0

    output_file = None
    if output_path:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_file = output_path.open("w", encoding="utf-8")
    try:
        for record in iter_split(split, data_dir):
            if limit is not None and count >= limit:
                break
            with Image.open(record.image_path) as image:
                start = time.perf_counter()
                lines = engine.read(image)
                seconds += time.perf_counter() - start

            words.add(
                compare_words(
                    " ".join(line.text for line in lines),
                    " ".join(line.text for line in record.ocr_lines),
                )
            )
            ours.add(fields_present(lines, record.raw_labels))
            dataset.add(fields_present(record.ocr_lines, record.raw_labels))
            if output_file:
                row = {"id": record.id, "lines": [line.model_dump() for line in lines]}
                output_file.write(json.dumps(row) + "\n")
            count += 1
    finally:
        if output_file:
            output_file.close()

    return {
        "split": split,
        "receipts": count,
        "engine": engine.name,
        "seconds_per_receipt": round(seconds / count, 3) if count else 0.0,
        "word_precision": round(words.precision, 4),
        "word_recall": round(words.recall, 4),
        "word_f1": round(words.f1, 4),
        "field_presence": {
            field: {
                "ours": round(ours.rate(field), 4),
                "dataset_ocr": round(dataset.rate(field), 4),
            }
            for field in FIELD_NAMES
        },
    }


def print_report(metrics: dict) -> None:
    print(
        f"\nSROIE {metrics['split']}: {metrics['receipts']} receipts | {metrics['engine']} | "
        f"{metrics['seconds_per_receipt']} s/receipt"
    )
    print("\nWords vs dataset OCR (bag of words, upper-cased):")
    print(f"  precision {metrics['word_precision']:.1%}")
    print(f"  recall    {metrics['word_recall']:.1%}")
    print(f"  F1        {metrics['word_f1']:.1%}")
    print("\nLabel text found verbatim in OCR output:")
    print(f"  {'field':<10}{'ours':>8}{'dataset OCR':>14}")
    for field, rates in metrics["field_presence"].items():
        print(f"  {field:<10}{rates['ours']:>8.1%}{rates['dataset_ocr']:>14.1%}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate Tesseract OCR on SROIE.")
    parser.add_argument("--split", choices=SPLITS, default="train")
    parser.add_argument("--limit", type=int, help="only the first N receipts")
    parser.add_argument("--psm", type=int, default=6)
    parser.add_argument("--scale", type=float, default=1.0)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--output", type=Path, help="save OCR lines as JSONL here")
    args = parser.parse_args()

    engine = TesseractEngine(psm=args.psm, scale=args.scale)
    metrics = evaluate(engine, args.split, args.data_dir, args.limit, args.output)
    print_report(metrics)


if __name__ == "__main__":
    main()
