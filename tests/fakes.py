"""Fake OCR, fake extractors and tiny documents shared by the API tests."""

import io

from PIL import Image

from docextract.extract.base import Extraction
from docextract.ocr.base import OcrLine

LINES = [
    OcrLine(text="SAMPLE STORE SDN BHD", box=(10, 10, 200, 30), confidence=0.95),
    OcrLine(text="LOT 1, JALAN A", box=(10, 40, 200, 60), confidence=0.9),
    OcrLine(text="DATE 05/02/2018", box=(10, 70, 200, 90), confidence=0.5),
    OcrLine(text="TOTAL RM 12.50", box=(10, 100, 200, 120), confidence=0.92),
]


class FakeOcr:
    name = "fake-ocr"

    def __init__(self) -> None:
        self.pages_seen = 0

    def read(self, image: Image.Image) -> list[OcrLine]:
        self.pages_seen += 1
        return LINES


class FixedExtractor:
    name = "fixed"

    def __init__(self, extraction: Extraction) -> None:
        self.extraction = extraction

    def extract(self, text: str) -> Extraction:
        return self.extraction


def png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(buffer, format="PNG")
    return buffer.getvalue()


def pdf_bytes(pages: int) -> bytes:
    images = [Image.new("RGB", (72, 72), "white") for _ in range(pages)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:])
    return buffer.getvalue()
