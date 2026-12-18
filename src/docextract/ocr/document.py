"""Turn an input document (PDF or image file) into page images, and OCR them."""

import argparse
import io
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image

from docextract.ocr.base import OcrEngine, OcrLine
from docextract.ocr.tesseract import TesseractEngine

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp", ".webp"}
# 300 DPI is the usual scanning resolution and what Tesseract is tuned for.
PDF_RENDER_DPI = 300


def read_document(path: Path, engine: OcrEngine) -> list[list[OcrLine]]:
    """OCR every page of a document. Returns one list of lines per page."""
    return [engine.read(page) for page in load_pages(path)]


def load_pages(path: Path) -> list[Image.Image]:
    """Return one RGB image per page. Image files are a single page."""
    path = Path(path)
    return load_pages_from_bytes(path.read_bytes(), path.name)


def is_supported(filename: str) -> bool:
    suffix = Path(filename).suffix.lower()
    return suffix == ".pdf" or suffix in IMAGE_SUFFIXES


def load_pages_from_bytes(
    data: bytes, filename: str, max_pages: int | None = None
) -> list[Image.Image]:
    """Same as `load_pages`, for a file already in memory (e.g. an HTTP upload).

    The file type is taken from the filename's extension. `max_pages` stops a huge PDF
    from tying up the server; extra pages are ignored.
    """
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        return render_pdf(data, max_pages=max_pages)
    if suffix in IMAGE_SUFFIXES:
        with Image.open(io.BytesIO(data)) as image:
            return [image.convert("RGB")]
    raise ValueError(f"unsupported file type {suffix!r}; expected .pdf or one of {IMAGE_SUFFIXES}")


def render_pdf(
    source: Path | bytes, dpi: int = PDF_RENDER_DPI, max_pages: int | None = None
) -> list[Image.Image]:
    """Rasterize the pages of a PDF. PDF units are points (1/72 inch), hence dpi / 72."""
    pdf = pdfium.PdfDocument(source)
    try:
        count = len(pdf) if max_pages is None else min(len(pdf), max_pages)
        return [pdf[i].render(scale=dpi / 72).to_pil().convert("RGB") for i in range(count)]
    finally:
        pdf.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="OCR a PDF or image and print its text lines.")
    parser.add_argument("path", type=Path)
    parser.add_argument("--psm", type=int, default=6)
    parser.add_argument("--scale", type=float, default=1.0)
    args = parser.parse_args()

    engine = TesseractEngine(psm=args.psm, scale=args.scale)
    for page_number, lines in enumerate(read_document(args.path, engine), start=1):
        print(f"--- page {page_number} ---")
        for line in lines:
            print(f"[{line.confidence:.2f}] {line.text}")


if __name__ == "__main__":
    main()
