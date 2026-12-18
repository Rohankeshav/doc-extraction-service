import pytest

from docextract.db import Base, make_engine, make_session_factory


@pytest.fixture
def session_factory():
    """A fresh in-memory SQLite database with the tables created, per test."""
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()
