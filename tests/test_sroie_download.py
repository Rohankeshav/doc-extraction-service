"""Tests for the Parquet -> files conversion. No network: we build a tiny Parquet file that
mimics the Hugging Face one and check that the loader can read what we unpack."""

import pyarrow as pa
import pyarrow.parquet as pq

from docextract.sroie import load_split
from docextract.sroie.download import parquet_url, polygon_to_box, unpack_split

FAKE_JPEG = b"\xff\xd8\xff\xe0fake-jpeg"


def make_row(record_id: str, total: str) -> dict:
    return {
        "image": {"bytes": FAKE_JPEG, "path": f"{record_id}.jpg"},
        "objects": {
            "bbox": [[[72, 326, 326, 72], [25, 25, 64, 64]]],
            "text": ["SHOP NAME"],
            "entities": {
                "company": "SHOP NAME",
                "date": "25/12/2018",
                "address": None,
                "total": total,
            },
        },
    }


def test_polygon_to_box():
    assert polygon_to_box([[72, 326, 326, 72], [25, 25, 64, 64]]) == [72, 25, 326, 64]


def test_parquet_url_is_pinned_to_a_revision():
    url = parquet_url("test")
    assert url.startswith("https://huggingface.co/datasets/rth/sroie-2019-v2/resolve/")
    assert "/resolve/main/" not in url
    assert url.endswith("/data/test-00000-of-00001.parquet")


def test_unpack_split_round_trips_through_loader(tmp_path):
    parquet_path = tmp_path / "train.parquet"
    pq.write_table(
        pa.Table.from_pylist([make_row("X1", "9.00"), make_row("X2", "RM 3")]), parquet_path
    )

    count = unpack_split(parquet_path, tmp_path / "sroie" / "train")

    assert count == 2
    records = load_split("train", tmp_path / "sroie")
    assert [r.id for r in records] == ["X1", "X2"]
    assert records[0].image_path.read_bytes() == FAKE_JPEG
    assert records[0].ocr_lines[0].box == (72, 25, 326, 64)
    assert records[1].ground_truth.to_comparable()["total"] == "3.00"
