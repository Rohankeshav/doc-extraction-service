"""The HTTP API.

    uv run docextract-api            # http://127.0.0.1:8000, interactive docs at /docs

Endpoints:
    GET  /health      liveness check for Docker / load balancers
    POST /extract     upload a PDF or image, get the four fields back as JSON (nothing stored)
    /documents/...    the same, but stored in the database for review (see documents.py)
"""

import os

from fastapi import FastAPI, Request, UploadFile
from sqlalchemy.orm import Session, sessionmaker

from docextract.api.documents import router as documents_router
from docextract.api.schemas import ExtractResponse
from docextract.api.settings import Settings
from docextract.api.uploads import process_upload
from docextract.db import make_engine, make_session_factory
from docextract.extract.claude import ClaudeExtractor
from docextract.extract.keyword import KeywordExtractor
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


def create_app(
    pipeline: Pipeline | None = None,
    settings: Settings | None = None,
    session_factory: sessionmaker[Session] | None = None,
) -> FastAPI:
    """Build the app. Tests pass a fake pipeline and an in-memory database."""
    settings = settings or Settings.from_env()
    app = FastAPI(
        title="docextract",
        description="Extract company, date, address and total from receipts.",
        version="0.1.0",
    )
    app.state.settings = settings
    app.state.pipeline = pipeline or build_pipeline(settings)
    app.state.session_factory = session_factory or make_session_factory(
        make_engine(settings.database_url)
    )
    app.include_router(documents_router)

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    # A plain `def` (not `async def`): OCR and the LLM call block, so FastAPI runs this
    # in its thread pool and the server can keep accepting other requests meanwhile.
    @app.post("/extract", response_model=ExtractResponse)
    def extract(request: Request, file: UploadFile) -> ExtractResponse:
        upload = process_upload(file, request.app.state.settings, request.app.state.pipeline)
        return upload.response

    return app


def main() -> None:
    import uvicorn

    host = os.environ.get("DOCEXTRACT_HOST", "127.0.0.1")
    port = int(os.environ.get("DOCEXTRACT_PORT", "8000"))
    uvicorn.run("docextract.api.app:create_app", factory=True, host=host, port=port)
