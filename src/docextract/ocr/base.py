"""What every OCR engine returns, and the interface an engine must implement."""

from typing import Protocol

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field


class OcrLine(BaseModel):
    """One line of text read from a page, with its bounding box in pixels."""

    model_config = ConfigDict(frozen=True)

    text: str
    box: tuple[int, int, int, int]  # (x_min, y_min, x_max, y_max)
    # 0.0-1.0, how sure the engine is about this line. None when unknown (e.g. dataset OCR).
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)


def lines_to_text(lines: list[OcrLine]) -> str:
    """Join lines with newlines, in the order the engine returned them."""
    return "\n".join(line.text for line in lines)


class OcrEngine(Protocol):
    """Anything with a `name` and a `read(image) -> lines` method is an OCR engine.

    Code that needs OCR depends on this interface, not on Tesseract, so a different
    engine (PaddleOCR, a cloud API) can be swapped in and compared later.
    """

    name: str

    def read(self, image: Image.Image) -> list[OcrLine]: ...
