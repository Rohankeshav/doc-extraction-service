"""Score receipt extraction with field-level precision, recall and F1.

For each field, a prediction and the ground truth are compared as the strings
from `Receipt.to_comparable()`:

- both equal and non-null: true positive
- both null: true negative, ignored (a field nobody has is not a success)
- predicted null, gold present: false negative (a miss)
- predicted present, gold null: false positive (invented)
- both present but different: one false positive and one false negative

Counts are summed over receipts before dividing (micro-average), per field and
overall. An extractor error is scored as an empty receipt, so every gold field
on that receipt is a miss, and the run continues.

Dev vs test
-----------
`dev` is every 5th training receipt by sorted id (0, 5, 10, ...). Prompt
changes are judged on dev. `test` is the official SROIE test split and should
be scored once, after the prompt is frozen.

Usage:
    uv run docextract-extract-eval --split dev --source dataset
    uv run docextract-extract-eval --split dev --source tesseract
    uv run docextract-extract-eval --split test --source dataset
"""

import argparse
import hashlib
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from docextract.extract.base import Extraction, Extractor
from docextract.extract.claude import (
    DEFAULT_MODEL,
    SYSTEM_PROMPT,
    AuthenticationFailed,
    ClaudeExtractor,
    public_error,
)
from docextract.extract.keyword import KeywordExtractor
from docextract.ocr.base import OcrEngine
from docextract.schema import FIELD_NAMES, Receipt
from docextract.sroie.loader import DEFAULT_DATA_DIR, SroieRecord, load_split

DEV_STRIDE = 5
EVAL_SPLITS = ("dev", "test")
SOURCES = ("dataset", "tesseract")
EXTRACTORS = ("claude", "keyword")
DEFAULT_OCR_DIR = Path("data/ocr")
DEFAULT_OUTPUT_DIR = Path("data/extract")


@dataclass
class FieldScore:
    """True positives, false positives and false negatives for one field."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    def observe(self, predicted: str | None, gold: str | None) -> None:
        if predicted == gold:
            if predicted is not None:
                self.tp += 1
            return
        if predicted is not None:
            self.fp += 1
        if gold is not None:
            self.fn += 1

    def add(self, other: "FieldScore") -> None:
        self.tp += other.tp
        self.fp += other.fp
        self.fn += other.fn

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        total = self.precision + self.recall
        return 2 * self.precision * self.recall / total if total else 0.0

    def as_dict(self) -> dict[str, float | int]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
        }


def carve_dev(
    records: list[SroieRecord], stride: int = DEV_STRIDE
) -> tuple[list[SroieRecord], list[SroieRecord]]:
    """Split train into `(dev, rest)` by sorted receipt id.

    Dev is every `stride`-th receipt, starting at the first. Sorting makes the
    split depend only on the ids, not on the order of the file.
    """
    ordered = sorted(records, key=lambda record: record.id)
    dev = [record for index, record in enumerate(ordered) if index % stride == 0]
    rest = [record for index, record in enumerate(ordered) if index % stride != 0]
    return dev, rest


def records_for_split(
    split: str, data_dir: Path = DEFAULT_DATA_DIR, limit: int | None = None
) -> list[SroieRecord]:
    """`dev` is carved from train. `test` is the official test split."""
    if split == "dev":
        dev, _rest = carve_dev(load_split("train", data_dir))
        records = dev
    elif split == "test":
        records = load_split("test", data_dir)
    else:
        raise ValueError(f"unknown split {split!r}; expected one of {EVAL_SPLITS}")
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be at least 1")
        records = records[:limit]
    return records


def dataset_texts(records: list[SroieRecord]) -> dict[str, str]:
    return {record.id: record.ocr_text for record in records}


def load_ocr_texts(path: Path) -> dict[str, str]:
    """Read a `docextract-ocr-eval` JSONL file into `{receipt id: text}`."""
    texts: dict[str, str] = {}
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            texts[row["id"]] = "\n".join(item["text"] for item in row["lines"])
    return texts


def ocr_texts_for_records(
    records: list[SroieRecord],
    data_dir: Path = DEFAULT_DATA_DIR,
    ocr_dir: Path = DEFAULT_OCR_DIR,
    engine: OcrEngine | None = None,
) -> dict[str, str]:
    """Text from the Tesseract cache. Builds the cache with `docextract-ocr-eval` if needed.

    Dev receipts come from train, so they use `tesseract-train.jsonl`. A cache
    that does not cover every requested id is rebuilt, because a partial file
    (for example from `--limit`) would silently drop receipts and change the score.
    """
    if not records:
        return {}
    ocr_split = "test" if records[0].split == "test" else "train"
    cache_path = ocr_dir / f"tesseract-{ocr_split}.jsonl"
    texts = load_ocr_texts(cache_path) if cache_path.exists() else {}
    needed = {record.id for record in records}
    if not needed <= texts.keys():
        if engine is None:
            from docextract.ocr.tesseract import TesseractEngine

            engine = TesseractEngine()
        from docextract.ocr.evaluate import evaluate as evaluate_ocr

        print(
            f"OCR cache {cache_path} does not cover this split; "
            f"running docextract-ocr-eval --split {ocr_split}."
        )
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        evaluate_ocr(engine, ocr_split, data_dir, output_path=cache_path)
        texts = load_ocr_texts(cache_path)
    missing = needed - texts.keys()
    if missing:
        sample = ", ".join(sorted(missing)[:5])
        raise FileNotFoundError(
            f"OCR cache {cache_path} is missing {len(missing)} receipts, including {sample}."
        )
    return {record.id: texts[record.id] for record in records}


def _empty_scores() -> dict[str, FieldScore]:
    return {field: FieldScore() for field in FIELD_NAMES}


def score_receipt(predicted: Receipt, gold: Receipt) -> dict[str, FieldScore]:
    pred = predicted.to_comparable()
    truth = gold.to_comparable()
    scores = _empty_scores()
    for field in FIELD_NAMES:
        scores[field].observe(pred[field], truth[field])
    return scores


def field_outcomes(predicted: dict[str, str | None], gold: dict[str, str | None]) -> dict[str, str]:
    outcomes: dict[str, str] = {}
    for field in FIELD_NAMES:
        if predicted[field] == gold[field]:
            outcomes[field] = "correct" if predicted[field] is not None else "blank"
        elif predicted[field] is None:
            outcomes[field] = "missing"
        elif gold[field] is None:
            outcomes[field] = "extra"
        else:
            outcomes[field] = "wrong"
    return outcomes


def error_row(record: SroieRecord, extraction: Extraction) -> dict | None:
    """One JSON object for a receipt that was wrong or invalid, or None if it matched."""
    predicted = (extraction.receipt or Receipt()).to_comparable()
    gold = record.ground_truth.to_comparable()
    if extraction.error is None and predicted == gold:
        return None
    return {
        "id": record.id,
        "error": extraction.error,
        "prediction": predicted,
        "ground_truth": gold,
        "fields": field_outcomes(predicted, gold),
    }


def evaluate(
    extractor: Extractor,
    records: list[SroieRecord],
    texts: dict[str, str],
    *,
    errors_path: Path | None = None,
    workers: int = 1,
    verbose: bool = False,
) -> dict:
    """Score `extractor` on these receipts. `texts` maps a receipt id to the text it sees."""
    if workers < 1:
        raise ValueError("workers must be at least 1")
    missing = [record.id for record in records if record.id not in texts]
    if missing:
        raise KeyError(f"no text for {len(missing)} receipts, including {missing[0]}")

    scores = _empty_scores()
    invalid = 0
    input_tokens = 0
    output_tokens = 0
    rows: list[dict] = []
    completed = 0
    progress_lock = threading.Lock()

    def run_one(record: SroieRecord) -> tuple[SroieRecord, Extraction]:
        nonlocal completed
        try:
            extraction = extractor.extract(texts[record.id])
        except AuthenticationFailed:
            raise
        except Exception as exc:
            extraction = Extraction(receipt=None, error=public_error(exc))
        if verbose:
            with progress_lock:
                completed += 1
                current = completed
            if current % 25 == 0 or current == len(records):
                print(f"  {current}/{len(records)}", flush=True)
        return record, extraction

    results: list[tuple[SroieRecord, Extraction]] = []
    if records:
        # One receipt first, so a rejected API key stops the run before the rest.
        results.append(run_one(records[0]))
        rest = records[1:]
        if rest:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results.extend(pool.map(run_one, rest))

    for record, extraction in results:
        input_tokens += extraction.input_tokens
        output_tokens += extraction.output_tokens
        if extraction.error:
            invalid += 1
        predicted = extraction.receipt or Receipt()
        for field, field_score in score_receipt(predicted, record.ground_truth).items():
            scores[field].add(field_score)
        row = error_row(record, extraction)
        if row is not None:
            rows.append(row)

    if errors_path is not None:
        errors_path.parent.mkdir(parents=True, exist_ok=True)
        with errors_path.open("w", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    overall = FieldScore()
    for field_score in scores.values():
        overall.add(field_score)
    return {
        "receipts": len(records),
        "extractor": extractor.name,
        "invalid_outputs": invalid,
        "mismatched_receipts": len(rows),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "per_field": {field: scores[field].as_dict() for field in FIELD_NAMES},
        "overall": overall.as_dict(),
    }


def print_report(metrics: dict) -> None:
    print(
        f"\nSROIE {metrics['split']} | {metrics['source']} text | {metrics['extractor']} | "
        f"{metrics['receipts']} receipts | {metrics['invalid_outputs']} invalid outputs"
    )
    header = f"  {'field':<10}{'precision':>12}{'recall':>10}{'f1':>10}{'tp':>8}{'fp':>8}{'fn':>8}"
    print(header)
    for field, score in metrics["per_field"].items():
        print(
            f"  {field:<10}{score['precision']:>12.1%}{score['recall']:>10.1%}"
            f"{score['f1']:>10.1%}{score['tp']:>8}{score['fp']:>8}{score['fn']:>8}"
        )
    overall = metrics["overall"]
    print(
        f"  {'overall':<10}{overall['precision']:>12.1%}{overall['recall']:>10.1%}"
        f"{overall['f1']:>10.1%}{overall['tp']:>8}{overall['fp']:>8}{overall['fn']:>8}"
    )
    if metrics.get("errors_path"):
        print(
            f"\n{metrics['mismatched_receipts']} receipts written to {metrics['errors_path']} "
            "(prediction vs ground truth)."
        )


def _quiet_loggers() -> None:
    # The HTTP client logs request metadata at INFO. Keep that off so a key in a
    # header cannot land in a log. Application errors are printed by us, scrubbed.
    for name in ("anthropic", "httpx", "httpx2", "httpcore", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)


def main() -> None:
    _quiet_loggers()
    parser = argparse.ArgumentParser(
        description="Evaluate Claude receipt extraction on SROIE. "
        "Defaults to the dev split; pass --split test only for the final score."
    )
    parser.add_argument("--split", choices=EVAL_SPLITS, default="dev")
    parser.add_argument("--source", choices=SOURCES, required=True)
    parser.add_argument("--limit", type=int, help="only the first N receipts of the split")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--extractor",
        choices=EXTRACTORS,
        default="claude",
        help="keyword = the rules-based baseline (no API key needed)",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--ocr-dir", type=Path, default=DEFAULT_OCR_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    args = parser.parse_args()

    if args.split == "test":
        print("Scoring the held-out test split. Run this once, after the prompt is frozen.")

    records = records_for_split(args.split, args.data_dir, args.limit)
    if args.source == "dataset":
        texts = dataset_texts(records)
    else:
        texts = ocr_texts_for_records(records, args.data_dir, args.ocr_dir)

    if args.extractor == "keyword":
        extractor: Extractor = KeywordExtractor()
    else:
        # The SDK reads ANTHROPIC_API_KEY when this client is created. The key is
        # never passed as an argument.
        extractor = ClaudeExtractor(model=args.model)

    suffix = f"-limit{args.limit}" if args.limit else ""
    prefix = "keyword-" if args.extractor == "keyword" else ""
    stem = f"{prefix}{args.split}-{args.source}{suffix}"
    errors_path = args.output_dir / f"{stem}-errors.jsonl"
    metrics_path = args.output_dir / f"{stem}-metrics.json"

    try:
        metrics = evaluate(
            extractor,
            records,
            texts,
            errors_path=errors_path,
            workers=args.workers,
            verbose=True,
        )
    except AuthenticationFailed as exc:
        raise SystemExit(str(exc)) from None

    metrics["split"] = args.split
    metrics["source"] = args.source
    if args.extractor == "claude":
        metrics["prompt_sha256"] = hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()[:12]
    metrics["errors_path"] = str(errors_path)
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print_report(metrics)
    print(f"metrics written to {metrics_path}")


if __name__ == "__main__":
    main()
