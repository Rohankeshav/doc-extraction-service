import os
import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from docextract.ocr import TesseractEngine
from docextract.ocr.tesseract import words_to_lines

needs_tesseract = pytest.mark.skipif(
    shutil.which("tesseract") is None, reason="tesseract binary not installed"
)


def fake_tesseract_output(words: list[dict]) -> dict[str, list]:
    """Build the parallel-lists dict that pytesseract.image_to_data(output_type=DICT) returns."""
    keys = ["block_num", "par_num", "line_num", "left", "top", "width", "height", "conf", "text"]
    return {key: [word[key] for word in words] for key in keys}


def word(text, line, left, top, conf=90.0, width=40, height=10, block=1, par=1):
    return {
        "block_num": block,
        "par_num": par,
        "line_num": line,
        "left": left,
        "top": top,
        "width": width,
        "height": height,
        "conf": conf,
        "text": text,
    }


def test_words_to_lines_groups_words_by_line():
    data = fake_tesseract_output(
        [
            word("", line=0, left=0, top=0, conf=-1),  # layout element, not a word
            word("TOTAL", line=1, left=10, top=100, conf=90),
            word("9.00", line=1, left=200, top=102, conf=70),
            word("THANK", line=2, left=10, top=130, conf=95),
            word("   ", line=2, left=60, top=130, conf=-1),  # whitespace-only: skipped
        ]
    )

    lines = words_to_lines(data)

    assert [line.text for line in lines] == ["TOTAL 9.00", "THANK"]
    assert lines[0].box == (10, 100, 240, 112)
    assert lines[0].confidence == pytest.approx(0.80)
    assert lines[1].confidence == pytest.approx(0.95)


def test_words_to_lines_separates_same_line_number_in_different_blocks():
    data = fake_tesseract_output(
        [
            word("LEFT", line=1, left=0, top=0, block=1),
            word("RIGHT", line=1, left=300, top=0, block=2),
        ]
    )
    assert [line.text for line in words_to_lines(data)] == ["LEFT", "RIGHT"]


def test_words_to_lines_maps_boxes_back_to_original_scale():
    data = fake_tesseract_output([word("A", line=1, left=20, top=40, width=10, height=20)])
    (line,) = words_to_lines(data, scale=2.0)
    assert line.box == (10, 20, 15, 30)


def test_words_to_lines_treats_negative_confidence_as_zero():
    data = fake_tesseract_output([word("A", line=1, left=0, top=0, conf=-1)])
    assert words_to_lines(data)[0].confidence == 0.0


def test_words_to_lines_empty_page():
    assert words_to_lines(fake_tesseract_output([])) == []


def render_text_image(lines: list[str]) -> Image.Image:
    font = ImageFont.load_default(size=32)
    image = Image.new("RGB", (700, 60 + 60 * len(lines)), "white")
    draw = ImageDraw.Draw(image)
    for i, text in enumerate(lines):
        draw.text((30, 30 + 60 * i), text, fill="black", font=font)
    return image


@needs_tesseract
def test_tesseract_reads_rendered_text():
    image = render_text_image(["SAMPLE STORE SDN BHD", "TOTAL RM 12.50"])

    lines = TesseractEngine().read(image)

    assert [line.text for line in lines] == ["SAMPLE STORE SDN BHD", "TOTAL RM 12.50"]
    for line in lines:
        x_min, y_min, x_max, y_max = line.box
        assert 0 <= x_min < x_max <= image.width
        assert 0 <= y_min < y_max <= image.height
        assert 0.5 < line.confidence <= 1.0


@needs_tesseract
def test_tesseract_scale_keeps_boxes_in_original_pixels():
    image = render_text_image(["TOTAL RM 12.50"])
    (normal,) = TesseractEngine(scale=1.0).read(image)
    (enlarged,) = TesseractEngine(scale=2.0).read(image)
    assert enlarged.text == normal.text
    for a, b in zip(normal.box, enlarged.box, strict=True):
        assert abs(a - b) <= 3


def test_tesseract_runs_single_threaded_by_default():
    # Importing the engine sets this for the tesseract subprocess (see the module comment).
    assert os.environ["OMP_THREAD_LIMIT"] == "1"
