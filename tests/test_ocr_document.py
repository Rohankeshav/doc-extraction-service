from pathlib import Path

import pytest
from PIL import Image

from docextract.ocr import OcrLine, load_pages, read_document
from docextract.ocr.document import is_supported, load_pages_from_bytes

FIXTURE_IMAGE = Path(__file__).parent / "fixtures" / "sroie" / "train" / "images" / "SYNTH0001.jpg"


class FakeEngine:
    """Satisfies the OcrEngine interface without Tesseract: reports each page's size."""

    name = "fake"

    def read(self, image: Image.Image) -> list[OcrLine]:
        return [
            OcrLine(text=f"{image.width}x{image.height}", box=(0, 0, image.width, image.height))
        ]


def make_pdf(path: Path, page_sizes_px: list[tuple[int, int]]) -> None:
    """Write a PDF with one blank page per size. Pillow saves at 72 DPI: 1 px = 1 point."""
    pages = [Image.new("RGB", size, "white") for size in page_sizes_px]
    pages[0].save(path, save_all=True, append_images=pages[1:], resolution=72)


def test_image_file_is_one_rgb_page():
    (page,) = load_pages(FIXTURE_IMAGE)
    assert page.mode == "RGB"
    assert page.size == (8, 8)


def test_pdf_renders_every_page_at_300_dpi(tmp_path):
    pdf_path = tmp_path / "invoice.pdf"
    make_pdf(pdf_path, [(72, 144), (144, 72)])  # 1x2 inch and 2x1 inch pages

    pages = load_pages(pdf_path)

    assert [page.size for page in pages] == [(300, 600), (600, 300)]
    assert all(page.mode == "RGB" for page in pages)


def test_unsupported_file_type(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("hello")
    with pytest.raises(ValueError, match="unsupported file type"):
        load_pages(path)


def test_read_document_returns_lines_per_page(tmp_path):
    pdf_path = tmp_path / "two_pages.pdf"
    make_pdf(pdf_path, [(72, 72), (72, 144)])

    pages = read_document(pdf_path, FakeEngine())

    assert [[line.text for line in lines] for lines in pages] == [["300x300"], ["300x600"]]


def test_load_pages_from_bytes_caps_pdf_pages(tmp_path):
    pdf_path = tmp_path / "long.pdf"
    make_pdf(pdf_path, [(72, 72)] * 4)
    pages = load_pages_from_bytes(pdf_path.read_bytes(), "long.pdf", max_pages=2)
    assert len(pages) == 2


def test_is_supported():
    assert is_supported("a.PDF") and is_supported("b.jpeg")
    assert not is_supported("c.txt")
