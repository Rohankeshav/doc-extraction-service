"""Stored documents: upload-and-save, list, view, page images, and human review.

POST  /documents                    upload, extract, save; returns the stored document
GET   /documents?status=needs_review list (newest first), filterable by status
GET   /documents/{id}                one document with fields, OCR lines and review state
GET   /documents/{id}/pages/{page}   the page as a PNG, for the review UI
PUT   /documents/{id}/review         save a reviewer's corrected values; status -> approved
"""

import datetime as dt
import hashlib
import io
from collections.abc import Iterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from docextract.api.schemas import DocumentDetail, DocumentList, DocumentSummary, ReviewRequest
from docextract.api.uploads import process_upload
from docextract.db import APPROVED, AUTO_APPROVED, NEEDS_REVIEW, STATUSES, Document, session_scope
from docextract.ocr.document import load_pages_from_bytes
from docextract.schema import Receipt

router = APIRouter(prefix="/documents", tags=["documents"])


def get_session(request: Request) -> Iterator[Session]:
    yield from session_scope(request.app.state.session_factory)


SessionDep = Annotated[Session, Depends(get_session)]


def get_document(session: Session, document_id: int) -> Document:
    document = session.get(Document, document_id)
    if document is None:
        raise HTTPException(status_code=404, detail=f"Document {document_id} not found.")
    return document


@router.post("", response_model=DocumentDetail, status_code=201)
def create_document(request: Request, file: UploadFile, session: SessionDep) -> DocumentDetail:
    upload = process_upload(file, request.app.state.settings, request.app.state.pipeline)
    response = upload.response
    document = Document(
        filename=upload.filename,
        content_sha256=hashlib.sha256(upload.data).hexdigest(),
        file_data=upload.data,
        status=NEEDS_REVIEW if response.needs_review else AUTO_APPROVED,
        extractor=response.extractor,
        fields={name: field.model_dump(mode="json") for name, field in response.fields.items()},
        pages=[[line.model_dump(mode="json") for line in page] for page in response.pages],
    )
    session.add(document)
    session.commit()
    return DocumentDetail.from_document(document)


@router.get("", response_model=DocumentList)
def list_documents(
    session: SessionDep,
    status: Annotated[str | None, Query(description=f"one of {STATUSES}")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DocumentList:
    if status is not None and status not in STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {STATUSES}")
    query = select(Document)
    count_query = select(func.count()).select_from(Document)
    if status is not None:
        query = query.where(Document.status == status)
        count_query = count_query.where(Document.status == status)
    documents = session.scalars(
        query.order_by(Document.id.desc()).limit(limit).offset(offset)
    ).all()
    return DocumentList(
        total=session.scalar(count_query) or 0,
        items=[DocumentSummary.from_document(d) for d in documents],
    )


@router.get("/{document_id}", response_model=DocumentDetail)
def read_document(document_id: int, session: SessionDep) -> DocumentDetail:
    return DocumentDetail.from_document(get_document(session, document_id))


@router.get("/{document_id}/pages/{page}", response_class=Response)
def read_page_image(document_id: int, page: int, session: SessionDep) -> Response:
    document = get_document(session, document_id)
    if not 0 <= page < len(document.pages):
        raise HTTPException(status_code=404, detail=f"Page {page} not found.")
    image = load_pages_from_bytes(document.file_data, document.filename, max_pages=page + 1)[page]
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return Response(content=buffer.getvalue(), media_type="image/png")


@router.put("/{document_id}/review", response_model=DocumentDetail)
def review_document(document_id: int, review: ReviewRequest, session: SessionDep) -> DocumentDetail:
    document = get_document(session, document_id)
    # Corrections go through the same Receipt validators as labels and model output,
    # so "RM 9" from a reviewer is stored as "9.00", exactly like everything else.
    try:
        receipt = Receipt.model_validate(review.model_dump())
    except ValidationError as exc:
        errors = [
            # Pydantic prefixes messages from our validators with "Value error, ".
            {"field": error["loc"][0], "message": error["msg"].removeprefix("Value error, ")}
            for error in exc.errors()
        ]
        raise HTTPException(status_code=422, detail=errors) from None
    document.reviewed_fields = receipt.model_dump(mode="json")
    document.status = APPROVED
    document.reviewed_at = dt.datetime.now(dt.UTC)
    session.commit()
    return DocumentDetail.from_document(document)
