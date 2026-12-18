"""OCR with Tesseract (https://github.com/tesseract-ocr/tesseract) via pytesseract.

pytesseract is a thin wrapper: it saves the image to a temp file, runs the `tesseract`
command-line program, and parses its output. The program itself must be installed
separately (`apt install tesseract-ocr` / `brew install tesseract`).
"""

import os
from collections import defaultdict

import pytesseract
from PIL import Image

from docextract.ocr.base import OcrLine

# Tesseract parallelizes one page across all cores with OpenMP. That helps a single job
# barely (0.38 s vs 0.32 s single-threaded on a SROIE receipt) and is disastrous when
# several jobs overlap: on a 4-core machine, 4 concurrent 4-thread jobs did not finish in
# 120 s, while 8 concurrent single-threaded jobs took 0.66 s in total (see M8). The API
# runs many OCR jobs at once, so each one gets a single thread. The `tesseract` process
# inherits this variable; set it yourself before importing to override.
os.environ.setdefault("OMP_THREAD_LIMIT", "1")


class TesseractEngine:
    """Read text lines from an image with Tesseract.

    psm: Tesseract's "page segmentation mode", i.e. what layout to expect. 6 means "a single
        uniform block of text". It found the most dates and totals on the SROIE train split
        (see docs/WALKTHROUGH_M2.md for the comparison).
    scale: resize factor applied before OCR. Enlarging can help with tiny text, but on SROIE
        it did not, so the default leaves images at their original size.
    """

    def __init__(self, psm: int = 6, scale: float = 1.0, lang: str = "eng") -> None:
        self.psm = psm
        self.scale = scale
        self.lang = lang
        self.name = f"tesseract psm={psm} scale={scale}"

    def read(self, image: Image.Image) -> list[OcrLine]:
        prepared = image.convert("L")  # grayscale: color carries no information for OCR
        if self.scale != 1.0:
            new_size = (round(image.width * self.scale), round(image.height * self.scale))
            prepared = prepared.resize(new_size, Image.Resampling.LANCZOS)
        data = pytesseract.image_to_data(
            prepared,
            lang=self.lang,
            config=f"--psm {self.psm}",
            output_type=pytesseract.Output.DICT,
        )
        return words_to_lines(data, scale=self.scale)


def words_to_lines(data: dict[str, list], scale: float = 1.0) -> list[OcrLine]:
    """Group Tesseract's word-level output into lines.

    `data` is the dict from `pytesseract.image_to_data(..., output_type=DICT)`: parallel
    lists with one entry per layout element. Entries with text are words; each word carries
    (block_num, par_num, line_num), which together identify the line it belongs to.
    Boxes are divided by `scale` so they refer to the original image's pixels.
    """
    words_by_line: dict[tuple[int, int, int], list[int]] = defaultdict(list)
    for i, text in enumerate(data["text"]):
        if text.strip():
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            words_by_line[key].append(i)

    lines = []
    for indexes in words_by_line.values():  # dicts keep insertion order = Tesseract's order
        lefts = [data["left"][i] for i in indexes]
        tops = [data["top"][i] for i in indexes]
        rights = [data["left"][i] + data["width"][i] for i in indexes]
        bottoms = [data["top"][i] + data["height"][i] for i in indexes]
        box = tuple(round(v / scale) for v in (min(lefts), min(tops), max(rights), max(bottoms)))
        confidences = [max(float(data["conf"][i]), 0.0) for i in indexes]  # -1 = "no score"
        lines.append(
            OcrLine(
                text=" ".join(data["text"][i].strip() for i in indexes),
                box=box,
                confidence=sum(confidences) / len(confidences) / 100,
            )
        )
    return lines
