"""The HTTP API.

    uv run docextract-api            # http://127.0.0.1:8000, interactive docs at /docs

Endpoints:
    GET  /health    liveness check for Docker / load balancers
    POST /extract   upload a PDF or image, get the four fields back as JSON
"""

import os

import pypdfium2 as pdfium
from fastapi import FastAPI, HTTPException, Request, UploadFile
from PIL import UnidentifiedImageError

from docextract.api.schemas import ExtractResponse
from docextract.api.settings import Settings
from docextract.extract.claude import AuthenticationFailed, ClaudeExtractor
from docextract.extract.keyword import KeywordExtractor
from docextract.ocr.document import IMAGE_SUFFIXES, is_supported, load_pages_from_bytes
from docextract.ocr.tesseract import TesseractEngine
from docextract.pipeline import Pipeline


def build_pipeline(settings: Settings) -> Pipeline:
    if settings.extractor == "keyword":
        extractor = KeywordExtractor()
    else:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set. Set it, or run with DOCEXTRACT_EXTRACTOR=keyword."
            )
        extractor = ClaudeExtractor()
    return Pipeline(ocr=TesseractEngine(), extractor=extractor)


def create_app(pipeline: Pipeline | None = None, settings: Settings | None = None) -> FastAPI:
    """Build the app. Tests pass a pipeline with fake OCR and a fake extractor."""
    settings = settings or Settings.from_env()
    app = FastAPI(
        title="docextract",
        description="Extract company, date, address and total from receipts.",
        version="0.1.0",
    )
    app.state.settings = settings
    app.state.pipeline = pipeline or build_pipeline(settings)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # A plain `def` (not `async def`): OCR and the LLM call block, so FastAPI runs this
    # in its thread pool and the server can keep accepting other requests meanwhile.
    @app.post("/extract", response_model=ExtractResponse)
    def extract(request: Request, file: UploadFile) -> ExtractResponse:
        settings: Settings = request.app.state.settings
        pipeline: Pipeline = request.app.state.pipeline
        filename = file.filename or "upload"

        if not is_supported(filename):
            raise HTTPException(
                status_code=415,
                detail=f"Unsupported file type. Upload a .pdf or one of {sorted(IMAGE_SUFFIXES)}.",
            )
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
            raise HTTPException(
                status_code=502, detail=f"Extraction failed: {result.extraction.error}"
            )

        return ExtractResponse.from_result(
            result, filename, pipeline.extractor.name, settings.review_threshold
        )

    return app


def main() -> None:
    import uvicorn

    host = os.environ.get("DOCEXTRACT_HOST", "127.0.0.1")
    port = int(os.environ.get("DOCEXTRACT_PORT", "8000"))
    uvicorn.run("docextract.api.app:create_app", factory=True, host=host, port=port)
