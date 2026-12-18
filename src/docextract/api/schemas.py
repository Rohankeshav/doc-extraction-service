"""The JSON shapes the API returns. FastAPI uses them for validation and for /docs."""

from pydantic import BaseModel, Field

from docextract.ocr.base import OcrLine
from docextract.pipeline import PipelineResult
from docextract.schema import FIELD_NAMES


class FieldSource(BaseModel):
    """An OCR line the value was found in, so a UI can highlight it on the page."""

    page: int
    box: tuple[int, int, int, int]
    text: str


class FieldResult(BaseModel):
    value: str | None = Field(description="Normalized value: ISO date, decimal string, text")
    confidence: float = Field(ge=0.0, le=1.0)
    needs_review: bool
    sources: list[FieldSource]


class ExtractResponse(BaseModel):
    filename: str
    extractor: str
    fields: dict[str, FieldResult]
    needs_review: bool = Field(description="True if any field needs review")
    pages: list[list[OcrLine]]
    timings_ms: dict[str, int]

    @classmethod
    def from_result(
        cls, result: PipelineResult, filename: str, extractor: str, review_threshold: float
    ) -> "ExtractResponse":
        values = result.receipt.model_dump(mode="json")  # date -> "2018-12-25", Decimal -> "9.00"
        fields = {}
        for name in FIELD_NAMES:
            grounded = result.fields[name]
            fields[name] = FieldResult(
                value=values[name],
                confidence=round(grounded.confidence, 3),
                needs_review=values[name] is None or grounded.confidence < review_threshold,
                sources=[
                    FieldSource(page=s.page, box=s.line.box, text=s.line.text)
                    for s in grounded.sources
                ],
            )
        return cls(
            filename=filename,
            extractor=extractor,
            fields=fields,
            needs_review=any(field.needs_review for field in fields.values()),
            pages=result.pages,
            timings_ms=result.timings_ms,
        )
