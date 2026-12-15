"""OCR: turn document images into text lines with boxes and confidences."""

from docextract.ocr.base import OcrEngine, OcrLine, lines_to_text
from docextract.ocr.document import load_pages, read_document
from docextract.ocr.tesseract import TesseractEngine

__all__ = [
    "OcrEngine",
    "OcrLine",
    "TesseractEngine",
    "lines_to_text",
    "load_pages",
    "read_document",
]
