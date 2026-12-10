"""Read the local SROIE copy produced by `docextract.sroie.download`.

Expected layout (one directory per split):

    data/sroie/
        train/
            labels.jsonl        one JSON object per receipt
            images/<id>.jpg
        test/
            ...

Each labels.jsonl line looks like:

    {"id": "X00016469612", "image": "images/X00016469612.jpg",
     "ocr_lines": [{"text": "TAN WOON YANN", "box": [72, 25, 326, 64]}, ...],
     "labels": {"company": "...", "date": "25/12/2018", "address": "...", "total": "9.00"}}
"""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from docextract.schema import Receipt

Split = Literal["train", "test"]
SPLITS: tuple[Split, ...] = ("train", "test")
DEFAULT_DATA_DIR = Path("data/sroie")
LABELS_FILE = "labels.jsonl"


class OcrLine(BaseModel):
    """One line of text from the dataset's own OCR, with its bounding box in pixels."""

    model_config = ConfigDict(frozen=True)

    text: str
    box: tuple[int, int, int, int]  # (x_min, y_min, x_max, y_max)


class SroieRecord(BaseModel):
    """One receipt: where its image is, what the OCR read, and the correct answer."""

    model_config = ConfigDict(frozen=True)

    id: str
    split: Split
    image_path: Path
    ocr_lines: list[OcrLine]
    # Labels exactly as the dataset wrote them, kept for debugging normalization.
    raw_labels: dict[str, str | None]
    # The same labels after `Receipt` normalization; this is what evals compare against.
    ground_truth: Receipt

    @property
    def ocr_text(self) -> str:
        """All OCR lines joined with newlines, in reading order."""
        return "\n".join(line.text for line in self.ocr_lines)


def iter_split(split: Split, data_dir: Path = DEFAULT_DATA_DIR) -> Iterator[SroieRecord]:
    """Yield the records of one split, in file order.

    Raises FileNotFoundError if the split (or an image it references) is missing, so a
    half-finished download fails loudly instead of silently producing fewer records.
    """
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}; expected one of {SPLITS}")
    split_dir = Path(data_dir) / split
    labels_path = split_dir / LABELS_FILE
    if not labels_path.exists():
        raise FileNotFoundError(
            f"{labels_path} not found. Run `uv run docextract-download-sroie` first."
        )

    with labels_path.open(encoding="utf-8") as f:
        for line_number, line in enumerate(f, start=1):
            if not line.strip():
                continue
            row = json.loads(line)
            image_path = split_dir / row["image"]
            if not image_path.exists():
                raise FileNotFoundError(f"{labels_path}:{line_number}: missing {image_path}")
            yield SroieRecord(
                id=row["id"],
                split=split,
                image_path=image_path,
                ocr_lines=row["ocr_lines"],
                raw_labels=row["labels"],
                ground_truth=Receipt.model_validate(row["labels"]),
            )


def load_split(split: Split, data_dir: Path = DEFAULT_DATA_DIR) -> list[SroieRecord]:
    """Load a whole split into memory (fine for SROIE: under 1,000 receipts)."""
    return list(iter_split(split, data_dir))
