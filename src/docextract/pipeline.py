"""The whole extraction flow for one document: pages -> OCR -> extractor -> grounded fields.

This module knows nothing about HTTP. The API (and anything else, such as a batch job)
calls `Pipeline.run` and gets a plain result object back.
"""

import time
from dataclasses import dataclass, field

from PIL import Image

from docextract.extract.base import Extraction, Extractor
from docextract.grounding import GroundedField, SourceLine, ground_field
from docextract.ocr.base import OcrEngine, OcrLine
from docextract.schema import FIELD_NAMES, Receipt


@dataclass
class PipelineResult:
    pages: list[list[OcrLine]]
    text: str
    extraction: Extraction
    fields: dict[str, GroundedField]
    timings_ms: dict[str, int] = field(default_factory=dict)

    @property
    def receipt(self) -> Receipt:
        return self.extraction.receipt or Receipt()


class Pipeline:
    def __init__(self, ocr: OcrEngine, extractor: Extractor) -> None:
        self.ocr = ocr
        self.extractor = extractor

    def run(self, pages: list[Image.Image]) -> PipelineResult:
        start = time.perf_counter()
        ocr_pages = [self.ocr.read(page) for page in pages]
        ocr_done = time.perf_counter()

        text = "\n".join(line.text for lines in ocr_pages for line in lines)
        extraction = self.extractor.extract(text)
        extract_done = time.perf_counter()

        receipt = extraction.receipt or Receipt()
        source_lines = [
            SourceLine(page=index, line=line)
            for index, lines in enumerate(ocr_pages)
            for line in lines
        ]
        fields = {name: ground_field(name, receipt, source_lines) for name in FIELD_NAMES}
        return PipelineResult(
            pages=ocr_pages,
            text=text,
            extraction=extraction,
            fields=fields,
            timings_ms={
                "ocr": round((ocr_done - start) * 1000),
                "extract": round((extract_done - ocr_done) * 1000),
            },
        )
