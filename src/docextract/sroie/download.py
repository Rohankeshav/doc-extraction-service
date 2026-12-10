"""Download SROIE 2019 from Hugging Face and unpack it into the layout `loader.py` reads.

Source: https://huggingface.co/datasets/rth/sroie-2019-v2 (CC-BY-2.0), a Parquet copy of the
ICDAR 2019 SROIE data (https://rrc.cvc.uab.es/?ch=13) with duplicate receipts removed. Each
row holds the JPEG bytes, the dataset's OCR lines with boxes, and the four task-3 labels.

Usage:
    uv run docextract-download-sroie [--data-dir data/sroie] [--force]
"""

import argparse
import json
import shutil
import urllib.request
from pathlib import Path

import pyarrow.parquet as pq

from docextract.sroie.loader import DEFAULT_DATA_DIR, LABELS_FILE, SPLITS, Split

HF_REPO = "rth/sroie-2019-v2"
# Pin a commit so everyone downloads byte-identical data, even if the repo changes later.
HF_REVISION = "ede4bd3cd7e687bd5580d0e3f52cda1b4e9bac1c"


def parquet_url(split: Split) -> str:
    return (
        f"https://huggingface.co/datasets/{HF_REPO}/resolve/{HF_REVISION}"
        f"/data/{split}-00000-of-00001.parquet"
    )


def download_file(url: str, destination: Path) -> None:
    """Stream `url` to `destination`, writing to a temp file first so an interrupted
    download never leaves a truncated file that looks complete."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_suffix(destination.suffix + ".part")
    with urllib.request.urlopen(url, timeout=60) as response, partial.open("wb") as out:
        shutil.copyfileobj(response, out)
    partial.rename(destination)


def polygon_to_box(polygon: list[list[int]]) -> list[int]:
    """Turn the dataset's corner polygon [[x1..x4], [y1..y4]] into [x_min, y_min, x_max, y_max]."""
    xs, ys = polygon
    return [min(xs), min(ys), max(xs), max(ys)]


def row_to_label(row: dict) -> tuple[str, bytes, dict]:
    """Convert one Parquet row into (record id, JPEG bytes, labels.jsonl entry)."""
    filename = row["image"]["path"]  # e.g. "X00016469612.jpg"
    record_id = Path(filename).stem
    objects = row["objects"]
    ocr_lines = [
        {"text": text, "box": polygon_to_box(polygon)}
        for text, polygon in zip(objects["text"], objects["bbox"], strict=True)
    ]
    label = {
        "id": record_id,
        "image": f"images/{record_id}.jpg",
        "ocr_lines": ocr_lines,
        "labels": objects["entities"],
    }
    return record_id, row["image"]["bytes"], label


def unpack_split(parquet_path: Path, split_dir: Path) -> int:
    """Write images/ and labels.jsonl for one split. Returns the number of records."""
    images_dir = split_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    with (split_dir / LABELS_FILE).open("w", encoding="utf-8") as labels_file:
        # Read in small batches: the train file holds ~300 MB of images.
        for batch in pq.ParquetFile(parquet_path).iter_batches(batch_size=64):
            for row in batch.to_pylist():
                record_id, image_bytes, label = row_to_label(row)
                (images_dir / f"{record_id}.jpg").write_bytes(image_bytes)
                labels_file.write(json.dumps(label, ensure_ascii=False) + "\n")
                count += 1
    return count


def download_sroie(data_dir: Path = DEFAULT_DATA_DIR, force: bool = False) -> dict[str, int]:
    """Download (if needed) and unpack every split. Returns {split: record count}."""
    counts = {}
    for split in SPLITS:
        parquet_path = data_dir / "raw" / f"{split}.parquet"
        if force or not parquet_path.exists():
            print(f"Downloading {split} split from {parquet_url(split)} ...")
            download_file(parquet_url(split), parquet_path)
        counts[split] = unpack_split(parquet_path, data_dir / split)
        print(f"{split}: {counts[split]} records -> {data_dir / split}")
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Download the SROIE 2019 receipts dataset.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--force", action="store_true", help="re-download even if cached")
    args = parser.parse_args()
    download_sroie(args.data_dir, force=args.force)


if __name__ == "__main__":
    main()
