"""The JSON shapes the API returns. FastAPI uses them for validation and for /docs."""

import datetime as dt

from pydantic import BaseModel, ConfigDict, Field

from docextract.db import Document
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


class DocumentSummary(BaseModel):
    """One row in the document list."""

    id: int
    filename: str
    status: str
    extractor: str
    created_at: dt.datetime | None
    values: dict[str, str | None] = Field(description="Reviewed values if approved, else extracted")
    fields_needing_review: list[str]

    @classmethod
    def from_document(cls, document: Document) -> "DocumentSummary":
        return cls(
            id=document.id,
            filename=document.filename,
            status=document.status,
            extractor=document.extractor,
            created_at=document.created_at,
            values=document.final_values(),
            fields_needing_review=[
                name for name, field in document.fields.items() if field["needs_review"]
            ],
        )


class DocumentDetail(DocumentSummary):
    fields: dict[str, FieldResult]
    pages: list[list[OcrLine]]
    reviewed_fields: dict[str, str | None] | None
    reviewed_at: dt.datetime | None

    @classmethod
    def from_document(cls, document: Document) -> "DocumentDetail":
        summary = DocumentSummary.from_document(document)
        return cls(
            **summary.model_dump(),
            fields=document.fields,
            pages=document.pages,
            reviewed_fields=document.reviewed_fields,
            reviewed_at=document.reviewed_at,
        )


class DocumentList(BaseModel):
    total: int
    items: list[DocumentSummary]


class ReviewRequest(BaseModel):
    """The reviewer's final value for every field (null = the receipt doesn't show it)."""

    model_config = ConfigDict(extra="forbid")

    company: str | None
    date: str | None
    address: str | None
    total: str | None
