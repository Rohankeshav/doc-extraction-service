"""The Alembic migrations create exactly the tables the models describe.

Runs on SQLite by default. Set TEST_DATABASE_URL to a disposable Postgres database
(CI does) to run the same checks there too.
"""

import os
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

from alembic import command
from docextract.db import Base, Document, make_engine, make_session_factory

ROOT = Path(__file__).parent.parent


def urls() -> list[str]:
    found = ["sqlite"]
    if os.environ.get("TEST_DATABASE_URL"):
        found.append("postgres")
    return found


@pytest.fixture(params=urls())
def database_url(request, tmp_path) -> str:
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'test.db'}"
    return os.environ["TEST_DATABASE_URL"]


def alembic_config(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    config.set_main_option("sqlalchemy.url", url)
    return config


def test_upgrade_matches_models_and_downgrade_cleans_up(database_url):
    config = alembic_config(database_url)
    command.upgrade(config, "head")
    engine = make_engine(database_url)
    try:
        with engine.connect() as connection:
            differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
        assert differences == []

        factory = make_session_factory(engine)
        with factory() as session:
            session.add(
                Document(
                    filename="a.png",
                    content_sha256="0" * 64,
                    file_data=b"x",
                    status="needs_review",
                    extractor="test",
                    fields={"total": {"value": "1.00"}},
                    pages=[[]],
                )
            )
            session.commit()
            stored = session.get(Document, 1) or session.query(Document).one()
            assert stored.fields == {"total": {"value": "1.00"}}
            assert stored.created_at is not None
            session.delete(stored)
            session.commit()
    finally:
        engine.dispose()
    command.downgrade(config, "base")
