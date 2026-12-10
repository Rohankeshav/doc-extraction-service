"""The SROIE 2019 receipts dataset (ICDAR 2019, task 3: key information extraction)."""

from docextract.sroie.loader import SPLITS, OcrLine, SroieRecord, iter_split, load_split

__all__ = ["SPLITS", "OcrLine", "SroieRecord", "iter_split", "load_split"]
