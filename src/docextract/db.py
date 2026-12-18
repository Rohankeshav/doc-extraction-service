"""Database tables and connection setup (SQLAlchemy 2.0 ORM).

One table, `documents`: every uploaded file, what was extracted from it, and what a
reviewer changed. The schema itself is created and changed by Alembic migrations
(`alembic/versions/`), never by the app at startup.

The same code runs on Postgres (Docker, production) and SQLite (local runs, fast tests).
`JSON().with_variant(JSONB, "postgresql")` uses Postgres' binary JSON type when available.
"""

import datetime as dt
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import JSON, DateTime, LargeBinary, String, create_engine, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, deferred, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

JsonType = JSON().with_variant(JSONB(), "postgresql")

# Document statuses.
NEEDS_REVIEW = "needs_review"  # at least one field is missing or low-confidence
AUTO_APPROVED = "auto_approved"  # every field passed the confidence threshold
APPROVED = "approved"  # a person reviewed it
STATUSES = (NEEDS_REVIEW, AUTO_APPROVED, APPROVED)


class Base(DeclarativeBase):
    pass


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    content_sha256: Mapped[str] = mapped_column(String(64), index=True)
    # deferred: the file is only loaded when something reads it (the page-image endpoint),
    # so listing documents never pulls megabytes of image data out of the database.
    file_data: Mapped[bytes] = deferred(mapped_column(LargeBinary, nullable=False))
    status: Mapped[str] = mapped_column(String(20), index=True)
    extractor: Mapped[str] = mapped_column(String(100))
    # {field: {"value", "confidence", "needs_review", "sources"}} as returned by /extract
    fields: Mapped[dict] = mapped_column(JsonType)
    # OCR lines per page: [[{"text", "box", "confidence"}, ...], ...]
    pages: Mapped[list] = mapped_column(JsonType)
    # The reviewer's final, normalized values: {field: value}. None until reviewed.
    reviewed_fields: Mapped[dict | None] = mapped_column(JsonType, nullable=True)
    created_at: Mapped[dt.datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    reviewed_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def final_values(self) -> dict[str, str | None]:
        """The reviewed values if a person approved them, otherwise the extracted ones."""
        if self.reviewed_fields is not None:
            return self.reviewed_fields
        return {name: field["value"] for name, field in self.fields.items()}


def make_engine(url: str) -> Engine:
    if url == "sqlite://":
        # An in-memory SQLite database exists per connection; StaticPool shares one
        # connection so every session (and thread) sees the same tables. Used by tests.
        return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    if url.startswith("sqlite:///"):
        Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        return create_engine(url, connect_args={"check_same_thread": False})
    # pool_pre_ping: check a pooled connection is alive before using it, so a database
    # restart does not surface as an error on the next request.
    return create_engine(url, pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


def session_scope(factory: sessionmaker[Session]) -> Iterator[Session]:
    """One session per request; FastAPI closes it when the request ends."""
    with factory() as session:
        yield session
