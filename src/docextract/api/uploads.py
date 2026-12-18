"""Upload handling shared by `POST /extract` and `POST /documents`: validate the file,
run the pipeline, and map every failure to the right HTTP status."""

from dataclasses import dataclass

import pypdfium2 as pdfium
from fastapi import HTTPException, UploadFile
from PIL import UnidentifiedImageError

from docextract.api.schemas import ExtractResponse
from docextract.api.settings import Settings
from docextract.extract.claude import AuthenticationFailed
from docextract.ocr.document import IMAGE_SUFFIXES, is_supported, load_pages_from_bytes
from docextract.pipeline import Pipeline


@dataclass
class ProcessedUpload:
    filename: str
    data: bytes
    response: ExtractResponse


def process_upload(file: UploadFile, settings: Settings, pipeline: Pipeline) -> ProcessedUpload:
    filename = file.filename or "upload"
    if not is_supported(filename):
        raise HTTPException(
            status_code=415,
            detail=f"Unsupported file type. Upload a .pdf or one of {sorted(IMAGE_SUFFIXES)}.",
        )
    # Read one byte more than allowed: if we get it, the file is too big, and we never
    # had to read the whole thing into memory.
    data = file.file.read(settings.max_upload_bytes + 1)
    if len(data) > settings.max_upload_bytes:
        raise HTTPException(
            status_code=413, detail=f"File larger than {settings.max_upload_mb:g} MB."
        )
    if not data:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    try:
        pages = load_pages_from_bytes(data, filename, max_pages=settings.max_pages)
    except (UnidentifiedImageError, pdfium.PdfiumError, OSError):
        raise HTTPException(
            status_code=422, detail="Could not read the file as a PDF or image."
        ) from None

    try:
        result = pipeline.run(pages)
    except AuthenticationFailed:
        raise HTTPException(
            status_code=503, detail="The extraction service is misconfigured."
        ) from None
    if result.extraction.error:
        raise HTTPException(status_code=502, detail=f"Extraction failed: {result.extraction.error}")

    response = ExtractResponse.from_result(
        result, filename, pipeline.extractor.name, settings.review_threshold
    )
    return ProcessedUpload(filename=filename, data=data, response=response)
